"""업로드 API (설계: core/API.md). 임베딩은 워커 몫 — 여기선 version INSERT까지만."""

import hashlib
import tempfile
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse

from core import crypto
from core.db import get_conn
from core.parsing import parse_file
from core.search import filter_relevant, search_chunks

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
ALLOWED_TYPES = {"pdf", "docx", "hwp", "txt"}

app = FastAPI(title="opensql-doc-pipeline")


def get_db():
    with get_conn() as conn:
        yield conn


def _validated_ext(filename: str | None) -> str:
    if not filename or ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(400, "잘못된 파일명")
    ext = Path(filename).suffix.lstrip(".").lower()
    if ext not in ALLOWED_TYPES:
        raise HTTPException(415, f"지원하지 않는 형식: {ext or '(확장자 없음)'}")
    return ext


async def _read_limited(file: UploadFile) -> bytes:
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"파일이 {MAX_UPLOAD_BYTES // (1024 * 1024)}MB를 초과")
    return data


def _parse_bytes(data: bytes, filename: str, ext: str):
    """임시 파일로 저장해 parse(file_path) 계약 호출, 응답 전 삭제 (원본 미보관)."""
    tmp = tempfile.NamedTemporaryFile(suffix=f".{ext}", delete=False)
    try:
        tmp.write(data)
        tmp.close()
        parsed = parse_file(tmp.name, filename, ext)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    if parsed.error:
        raise HTTPException(422, f"파싱 실패: {parsed.error}")
    return parsed


def _insert_version(cur, doc_id: int, version_no: int, data: bytes, parsed) -> int:
    # 암호화는 DB 안에서 일어난다. 키는 파라미터로만 전달되고 DB에 저장되지 않는다.
    cur.execute(
        f"""INSERT INTO document_versions
           (document_id, version_no, content_hash, full_text, page_count)
           VALUES (%s, %s, %s, {crypto.encrypt_sql()}, %s) RETURNING id""",
        (
            doc_id,
            version_no,
            hashlib.sha256(data).hexdigest(),
            parsed.text,
            crypto.enc_key(),
            parsed.page_count,
        ),
    )
    return cur.fetchone()[0]


@app.post("/documents", status_code=201)
async def upload_document(file: UploadFile, conn=Depends(get_db)):
    ext = _validated_ext(file.filename)
    data = await _read_limited(file)
    parsed = _parse_bytes(data, file.filename, ext)
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO documents (filename, filetype) VALUES (%s, %s) RETURNING id",
            (file.filename, ext),
        )
        doc_id = cur.fetchone()[0]
        ver_id = _insert_version(cur, doc_id, 1, data, parsed)
    conn.commit()
    return {
        "document_id": doc_id,
        "version_id": ver_id,
        "version_no": 1,
        "status": "pending",
    }


@app.post("/documents/{doc_id}/versions")
async def upload_new_version(
    doc_id: int, file: UploadFile, response: Response, conn=Depends(get_db)
):
    ext = _validated_ext(file.filename)
    data = await _read_limited(file)
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM documents WHERE id = %s", (doc_id,))
        if cur.fetchone() is None:
            raise HTTPException(404, "문서 없음")
        cur.execute(
            """SELECT version_no, content_hash FROM document_versions
               WHERE document_id = %s ORDER BY version_no DESC LIMIT 1""",
            (doc_id,),
        )
        latest_no, latest_hash = cur.fetchone() or (0, None)

    if hashlib.sha256(data).hexdigest() == latest_hash:
        return {"document_id": doc_id, "version_no": latest_no, "skipped": True}

    parsed = _parse_bytes(data, file.filename, ext)
    with conn.cursor() as cur:
        ver_id = _insert_version(cur, doc_id, latest_no + 1, data, parsed)
    conn.commit()
    response.status_code = 201
    return {
        "document_id": doc_id,
        "version_id": ver_id,
        "version_no": latest_no + 1,
        "status": "pending",
    }


@app.get("/documents")
def list_documents(conn=Depends(get_db)):
    with conn.cursor() as cur:
        cur.execute(
            """SELECT d.id, d.filename, d.filetype, v.version_no, v.status
               FROM documents d
               LEFT JOIN LATERAL (
                   SELECT version_no, status FROM document_versions
                   WHERE document_id = d.id ORDER BY version_no DESC LIMIT 1
               ) v ON true
               ORDER BY d.id"""
        )
        return [
            {
                "document_id": r[0],
                "filename": r[1],
                "filetype": r[2],
                "latest_version_no": r[3],
                "status": r[4],
            }
            for r in cur.fetchall()
        ]


_embedder = None


def get_embed():
    """검색 질의 임베딩 함수 — 첫 호출에서 BGE-M3 lazy 로드 (테스트는 오버라이드)."""
    global _embedder
    if _embedder is None:
        from core.embedding import Embedder

        _embedder = Embedder()
    return _embedder.embed


@app.get("/search")
def search(q: str, top_k: int = 5, conn=Depends(get_db), embed=Depends(get_embed)):
    q = q.strip()
    if not q:
        raise HTTPException(400, "빈 질의")
    if len(q) > 500:
        raise HTTPException(400, "질의는 500자 이하")
    return {"query": q, "results": filter_relevant(search_chunks(conn, embed([q])[0], top_k))}


@app.get("/changelog")
def changelog(limit: int = 20, conn=Depends(get_db)):
    limit = max(1, min(int(limit), 100))
    with conn.cursor() as cur:
        cur.execute(
            """SELECT cl.id, cl.op, cl.processed_at IS NOT NULL,
                      d.filename, dv.version_no, cl.created_at
               FROM change_log cl
               LEFT JOIN document_versions dv ON dv.id = cl.version_id
               LEFT JOIN documents d ON d.id = dv.document_id
               ORDER BY cl.id DESC LIMIT %s""",
            (limit,),
        )
        return {
            "events": [
                {
                    "id": r[0],
                    "op": r[1],
                    "processed": r[2],
                    "filename": r[3],
                    "version_no": r[4],
                    "created_at": r[5].isoformat(),
                }
                for r in cur.fetchall()
            ]
        }


@app.get("/demo")
def demo_page():
    return FileResponse(
        Path(__file__).parent / "static" / "demo.html", media_type="text/html"
    )


@app.get("/documents/{doc_id}")
def document_detail(doc_id: int, conn=Depends(get_db)):
    with conn.cursor() as cur:
        cur.execute("SELECT filename, filetype FROM documents WHERE id = %s", (doc_id,))
        row = cur.fetchone()
        if row is None:
            raise HTTPException(404, "문서 없음")
        cur.execute(
            """SELECT version_no, status, error, created_at FROM document_versions
               WHERE document_id = %s ORDER BY version_no""",
            (doc_id,),
        )
        versions = [
            {
                "version_no": r[0],
                "status": r[1],
                "error": r[2],
                "created_at": r[3].isoformat(),
            }
            for r in cur.fetchall()
        ]
    return {
        "document_id": doc_id,
        "filename": row[0],
        "filetype": row[1],
        "versions": versions,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
