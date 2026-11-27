import os
import sys
import unittest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from analytics import _SCIENTIFIC_DB_SPECS
from lead_discovery.spain_discovery import (
    is_es_non_client_entity,
    map_cnae_to_science351_sector,
    validate_es_company_identity_and_domain,
)


class TestSpainDiscovery(unittest.TestCase):
    def test_spain_domain_and_identity_validation(self):
        ok_es, _ = validate_es_company_identity_and_domain(
            "Ercros, S.A.", "https://www.ercros.es", "Polímeros PVC Barcelona", cif="A08000630"
        )
        self.assertTrue(ok_es)

        ok_com, _ = validate_es_company_identity_and_domain(
            "SP Group", "https://www.spg-pack.com", "Planta en Córdoba 14001, Tel +34 957000000, ANAIP"
        )
        self.assertTrue(ok_com)

        ok_eu, _ = validate_es_company_identity_and_domain(
            "PlastIberia", "https://plastiberia.eu", "Beneficiario CDTI en Valencia, CIF B46123456"
        )
        self.assertTrue(ok_eu)

        # Sem prova de operação em Espanha -> rejeitado
        bad_com, _ = validate_es_company_identity_and_domain(
            "Global Pack", "https://globalpack.com", "Packaging manufacturer in Chicago, Illinois"
        )
        self.assertFalse(bad_com)

        # TLD estrangeiro sem fábrica em Espanha -> rejeitado
        bad_uk, _ = validate_es_company_identity_and_domain(
            "BritResins", "https://britresins.co.uk", "Resins manufacturer in Manchester"
        )
        self.assertFalse(bad_uk)

    def test_spain_blacklist_blocks_ctos_universities_associations_distributors(self):
        for name, dom in [
            ("AIMPLAS Instituto Tecnológico del Plástico", "https://www.aimplas.es"),
            ("AITEX", "https://www.aitex.es"),
            ("INESCOP", "https://www.inescop.es"),
            ("ITENE", "https://www.itene.com"),
            ("AINIA", "https://www.ainia.es"),
            ("TECNALIA", "https://www.tecnalia.com"),
            ("Eurecat", "https://eurecat.org"),
            ("CTAG", "https://www.ctag.com"),
            ("Universidad Politécnica de Valencia", "https://www.upv.es"),
            ("ANAIP", "https://www.anaip.es"),
            ("FEIQUE", "https://www.feique.org"),
            ("Brenntag Química", "https://www.brenntag.com"),
        ]:
            blocked, _ = is_es_non_client_entity(name, dom)
            self.assertTrue(blocked, msg=f"Devia bloquear entidade não-cliente ES: {name}")

    def test_cnae_2009_mapping_and_module4_sources(self):
        sec22, dir22, _ = map_cnae_to_science351_sector("2222", "Envases plásticos")
        self.assertEqual(sec22, "Embalagens & Plásticos")
        self.assertIn("Ley 7/2022", dir22)

        sec20, dir20, _ = map_cnae_to_science351_sector("2030", "Pinturas y barnices")
        self.assertEqual(sec20, "Tintas, Resinas & Químicos")
        self.assertIn("REACH", dir20)

        sec10, dir10, _ = map_cnae_to_science351_sector("1051", "Industrias lácteas")
        self.assertEqual(sec10, "Agroindústria & Subprodutos")
        self.assertIn("Ley 7/2022", dir10)

        sec17, _, _ = map_cnae_to_science351_sector("1712", "Fabricación de papel")
        self.assertEqual(sec17, "Papel & Cartão")

        db_ids = {db_id for db_id, _ in _SCIENTIFIC_DB_SPECS}
        self.assertIn("digital_csic", db_ids)
        self.assertIn("oepm_invenes", db_ids)


if __name__ == "__main__":
    unittest.main(verbosity=2)
