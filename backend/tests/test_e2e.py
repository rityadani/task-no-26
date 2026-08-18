from __future__ import annotations

from tests.e2e_test import main


if __name__ == "__main__":
    raise SystemExit(main())


def test_backend_e2e_suite():
    from tests.e2e_test import TantraDIE2ETest

    suite = TantraDIE2ETest()
    passed, total, results = suite.run_all()
    assert passed == total, f"{passed}/{total} backend checks passed: {results}"
