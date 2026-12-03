"""Every spelling of a Mexican number must land on the same key."""
import unittest

from core.telefonos import clave_telefono, normalize_phone_mx, variantes_wa


class NormalizePhoneMXTests(unittest.TestCase):
    def test_521_52_mas52_y_10_digitos_son_el_mismo(self):
        formas = ["5214432275275", "524432275275", "+52 443 227 5275", "+52 1 (443) 227-5275",
                  "4432275275", "443-227-5275", "(443) 227 5275", "0444432275275", "00524432275275"]
        for forma in formas:
            self.assertEqual(normalize_phone_mx(forma), "524432275275", forma)
            self.assertEqual(clave_telefono(forma), "4432275275", forma)

    def test_no_mexicanos_y_texto_no_se_destruyen(self):
        self.assertEqual(normalize_phone_mx("+1 (415) 555-0100"), "14155550100")
        self.assertEqual(normalize_phone_mx("+34 612 345 678"), "34612345678")
        self.assertEqual(normalize_phone_mx("443 227 5275 ext 12"), "443 227 5275 ext 12")
        self.assertEqual(normalize_phone_mx(""), "")
        self.assertEqual(normalize_phone_mx(None), "")

    def test_variantes_de_whatsapp(self):
        self.assertEqual(variantes_wa("5214432275275"), ["524432275275", "5214432275275"])
        self.assertEqual(variantes_wa("4432275275"), ["524432275275", "5214432275275"])
        self.assertEqual(variantes_wa("14155550100"), ["14155550100"])


if __name__ == "__main__":
    unittest.main()
