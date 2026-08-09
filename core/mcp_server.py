"""MCP 검색 서버 — stdio (설계: core/MCP.md).

실행:  DATABASE_URL=... uv run python -m core.mcp_server
연동:  claude mcp add opensql-doc -e DATABASE_URL=... -- uv run python -m core.mcp_server
"""

from mcp.server.fastmcp import FastMCP

from core.db import get_conn
from core.diff import diff_versions
from core.embedding import Embedder
from core.search import filter_relevant, get_document, search_chunks

MAX_QUERY_CHARS = 1000

mcp = FastMCP("opensql-doc-search")
_embedder = Embedder()  # 프로세스당 1회 lazy 로딩


@mcp.tool()
def search_documents(query: str, top_k: int = 5) -> list[dict]:
    """업로드된 한글 문서에서 의미 기반(벡터 유사도) 검색을 한다.

    문서와 무관한 질의는 빈 리스트를 반환한다(절대 하한 + 상대 비율,
    GET /search와 동일 — filter_relevant 참조).

    Args:
        query: 자연어 검색 질의
        top_k: 반환할 청크 수 (1~20, 기본 5)
    """
    vec = _embedder.embed([query[:MAX_QUERY_CHARS]])[0]
    with get_conn() as conn:
        return filter_relevant(search_chunks(conn, vec, top_k))


@mcp.tool()
def get_document_info(document_id: int) -> dict:
    """검색 결과 출처 문서의 메타데이터와 버전 이력을 조회한다."""
    with get_conn() as conn:
        doc = get_document(conn, document_id)
    return doc or {"error": f"문서 없음: {document_id}"}


@mcp.tool()
def get_document_diff(
    document_id: int,
    from_version: int | None = None,
    to_version: int | None = None,
) -> dict:
    """문서의 두 버전을 비교해 추가·삭제된 내용을 반환한다.

    버전을 지정하지 않으면 최신 버전과 그 직전 버전을 비교한다.

    Args:
        document_id: 대상 문서 id
        from_version: 비교 기준(옛) 버전. 미지정 시 to_version의 직전
        to_version: 비교 대상(새) 버전. 미지정 시 최신
    """
    with get_conn() as conn:
        try:
            return diff_versions(conn, document_id, from_version, to_version)
        except (LookupError, ValueError) as e:
            # 예외 대신 dict — stdio MCP에서 클라이언트가 다루기 쉽다
            # (get_document_info와 동일한 관례)
            return {"error": str(e)}


if __name__ == "__main__":
    mcp.run()  # stdio
