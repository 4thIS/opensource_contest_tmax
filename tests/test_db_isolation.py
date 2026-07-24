"""테스트가 데모 DB(opensql_doc)가 아닌 전용 DB(opensql_test)를 쓰는지 보증.

회귀 방지: 예전엔 테스트 픽스처가 데모와 같은 DB를 DROP해 시연 데이터가 날아갔다.
conftest.py가 TEST_DATABASE_URL 기본값을 opensql_test로 잡아 격리한다.
"""

import os


def test_tests_target_isolated_db_not_demo():
    dsn = os.environ.get("TEST_DATABASE_URL", "")
    assert dsn.endswith("/opensql_test"), f"테스트 DSN이 격리 DB가 아님: {dsn!r}"
    assert "opensql_doc" not in dsn, "데모 DB(opensql_doc)를 가리키면 안 됨"
