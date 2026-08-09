"""업로드 API (설계: core/API.md). 임베딩은 워커 몫 — 여기선 version INSERT까지만."""

import hashlib
import tempfile
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse

from core import crypto
from core.db import get_conn
from core.diff import diff_versions
from core.parsing import parse_file
from core.search import filter_relevant, search_chunks

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
ALLOWED_TYPES = {"pdf", "docx", "hwp", "txt"}

# 이 시간 넘게 미처리 이벤트가 쌓여 있으면 워커가 멈춘 것으로 본다.
# 워커 폴링 주기(기본 3초)와 임베딩 시간(문서당 수 초)을 감안한 값.
WORKER_STALE_SECONDS = 120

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


@app.delete("/documents/{doc_id}")
def delete_document(doc_id: int, conn=Depends(get_db)):
    """문서와 그 전 버전·청크를 삭제한다.

    FK CASCADE로 versions → chunks가 함께 지워지고, versions의 DELETE 트리거가
    `change_log`에 `op='delete'` 이벤트를 남긴다(CASCADE도 행 트리거를 발동시킨다 —
    실측 확인). 워커는 그 이벤트를 보고 로그를 처리 완료로 찍는다. 청크는 이미
    CASCADE로 지워졌으므로 워커가 따로 할 일은 없다.

    change_log에는 version_id FK가 없다 — 이미 삭제된 버전 id를 감사 기록으로
    남기기 위한 의도적 설계다(core/SCHEMA.md).
    """
    with conn.cursor() as cur:
        cur.execute("SELECT filename FROM documents WHERE id = %s", (doc_id,))
        row = cur.fetchone()
        if row is None:
            raise HTTPException(404, "문서 없음")
        cur.execute(
            "SELECT count(*) FROM document_versions WHERE document_id = %s", (doc_id,)
        )
        version_count = cur.fetchone()[0]
        cur.execute("DELETE FROM documents WHERE id = %s", (doc_id,))
    conn.commit()
    return {
        "document_id": doc_id,
        "filename": row[0],
        "deleted_versions": version_count,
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


@app.get("/health")
def health(response: Response):
    """시스템 상태. DB가 죽어 있어도 응답해야 하므로 커넥션을 직접 다룬다.

    임베딩 모델을 건드리지 않는다 — 헬스체크는 빨라야 하고, 모델 로딩(약 21초)이
    끼면 모니터링 타임아웃에 걸린다.
    """
    import time

    out: dict = {"status": "ok", "database": {"reachable": False}}
    t0 = time.monotonic()
    try:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT count(*) FILTER (WHERE processed_at IS NULL),
                          max(processed_at)
                   FROM change_log"""
            )
            pending, last_processed = cur.fetchone()
            cur.execute("SELECT status, count(*) FROM document_versions GROUP BY status")
            by_status = {r[0]: r[1] for r in cur.fetchall()}
    except Exception as e:
        # DB 불가용 자체가 헬스체크의 핵심 관측 대상이다 — 500으로 터뜨리지 않는다.
        out["status"] = "unavailable"
        out["database"]["error"] = f"{type(e).__name__}"
        response.status_code = 503
        return out

    out["database"] = {
        "reachable": True,
        "latency_ms": round((time.monotonic() - t0) * 1000, 1),
    }
    out["worker"] = {
        "pending_events": pending,
        "last_processed_at": last_processed.isoformat() if last_processed else None,
    }
    out["documents"] = {
        "versions_by_status": by_status,
        "failed": by_status.get("failed", 0),
    }

    # 미처리 이벤트가 오래 남아 있으면 워커가 멈춘 것이다. DB는 살아 있으니
    # 200이 아니라 503으로 알려 모니터링이 워커 재기동을 판단할 수 있게 한다.
    if pending and last_processed is not None:
        from datetime import datetime, timezone

        age = (datetime.now(timezone.utc) - last_processed).total_seconds()
        if age > WORKER_STALE_SECONDS:
            out["status"] = "degraded"
            out["worker"]["stale"] = True
            out["worker"]["seconds_since_last_processed"] = round(age)
            response.status_code = 503
    return out


@app.get("/demo")
def demo_page():
    return FileResponse(
        Path(__file__).parent / "static" / "demo.html", media_type="text/html"
    )


@app.get("/documents/{doc_id}/diff")
def document_diff(
    doc_id: int,
    from_version: int | None = None,
    to_version: int | None = None,
    conn=Depends(get_db),
):
    """두 버전을 비교해 추가·삭제된 줄을 반환. 미지정 시 최신 vs 직전."""
    try:
        return diff_versions(conn, doc_id, from_version, to_version)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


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
