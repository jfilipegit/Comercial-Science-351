"""Testes para o conector Google CSE com cache obrigatória e limite diário de 90 pedidos."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from lead_discovery.connectors import GOOGLE_CSE_DAILY_LIMIT, google_cse_search
from scientific_engine.cache import get_daily_api_usage_count, log_api_usage


class TestGoogleCseQuotaAndCache(unittest.TestCase):
    def test_cache_hit_and_daily_90_limit(self):
        self.assertEqual(GOOGLE_CSE_DAILY_LIMIT, 90)
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "cse_test.db")
            prev_pg = os.environ.get("DATABASE_URL")
            prev_k = os.environ.get("GOOGLE_CSE_API_KEY")
            prev_cx = os.environ.get("GOOGLE_CSE_CX")
            os.environ["DATABASE_URL"] = ""
            os.environ["GOOGLE_CSE_API_KEY"] = "test-key"
            os.environ["GOOGLE_CSE_CX"] = "f2079e4c745ea4776"
            try:
                fake_resp = MagicMock()
                fake_resp.status_code = 200
                fake_resp.json.return_value = {
                    "items": [{"title": "EINF Test", "link": "https://empresa.es/einf.pdf", "snippet": "PPWR"}]
                }
                with patch("lead_discovery.connectors.requests.get", return_value=fake_resp) as mock_get:
                    # 1.ª chamada: vai à API e grava em cache
                    items1, st1 = google_cse_search("EINF envases", max_results=5, gl="es", db_path=db_path)
                    self.assertEqual(st1, "ok_cse")
                    self.assertEqual(len(items1), 1)
                    self.assertEqual(mock_get.call_count, 1)
                    self.assertEqual(get_daily_api_usage_count("google_cse", db_path=db_path), 1)

                    # 2.ª chamada igual: lê da cache sem chamar HTTP nem gastar quota
                    items2, st2 = google_cse_search("EINF envases", max_results=5, gl="es", db_path=db_path)
                    self.assertEqual(st2, "ok_cse_cached")
                    self.assertEqual(len(items2), 1)
                    self.assertEqual(mock_get.call_count, 1)
                    self.assertEqual(get_daily_api_usage_count("google_cse", db_path=db_path), 1)

                    # Simular atingir os 90 pedidos diários
                    log_api_usage("google_cse", "search", cache_hit=False, credits_used=89, query_text="bulk", db_path=db_path)
                    self.assertEqual(get_daily_api_usage_count("google_cse", db_path=db_path), 90)

                    # 91.º pedido não em cache deve ser bloqueado localmente sem HTTP
                    items3, st3 = google_cse_search("nova query sem cache", max_results=5, gl="es", db_path=db_path)
                    self.assertEqual(st3, "cse_daily_limit_reached")
                    self.assertEqual(items3, [])
                    self.assertEqual(mock_get.call_count, 1)
            finally:
                for k, v in (("DATABASE_URL", prev_pg), ("GOOGLE_CSE_API_KEY", prev_k), ("GOOGLE_CSE_CX", prev_cx)):
                    if v is not None:
                        os.environ[k] = v
                    else:
                        os.environ.pop(k, None)


if __name__ == "__main__":
    unittest.main()
