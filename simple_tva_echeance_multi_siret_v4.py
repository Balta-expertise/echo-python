#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TVA - Multi-SIRET (Espace pro impots.gouv) - v4 (avec étape "Déclarer")

Flow par SIRET:
1) Accueil -> "Choisir un dossier" -> saisir SIRET -> valider (ou fallback manuel)
2) Accueil -> cliquer "TVA"
3) Page intermédiaire -> cliquer "Déclarer" / "Déclarer TVA" (si présent)
4) Si page "Choisir une activité pour déclarer la TVA" -> sélectionner activité + Valider
5) Basculer sur onglet E-Services si ouvert
6) Lire "Date limite de dépôt" (colonne du tableau #periodes si disponible, sinon fallback texte)

Dépendances:
  pip install selenium webdriver-manager
"""

import argparse
import json
import os
import re
import time
from datetime import datetime
from typing import List, Dict, Optional, Tuple

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager


START_URL = "https://cfspro.impots.gouv.fr/"
ACCUEIL_URL = "https://cfspro.impots.gouv.fr/mire/accueil.do"
CHOISIR_DOSSIER_URL = "https://cfspro.impots.gouv.fr/mire/afficherChoisirDossier.do?action=choixDossier&idth=dossier1"

SIRETS_DEFAULT = [
    "92116012300013",
    "85380191800029",
]

# Répertoire du script
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

DEBUG_DIR = os.path.join(SCRIPT_DIR, "debug")
os.makedirs(DEBUG_DIR, exist_ok=True)


def digits(s: str) -> str:
    return re.sub(r"\D+", "", s or "")


def save_debug_html(driver: webdriver.Chrome, name: str) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", name)[:110]
    path = os.path.join(DEBUG_DIR, f"{ts}_{safe}.html")
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(driver.page_source or "")
        print(f"[DEBUG] HTML sauvegardé: {path}")
    except Exception as e:
        print(f"[DEBUG] impossible d'écrire debug: {e}")
    return path


def load_sirets_from_json(path: str) -> List[str]:
    # Convertir en chemin absolu si c'est un chemin relatif
    if not os.path.isabs(path):
        # Si le fichier n'existe pas dans le répertoire courant, essayer dans le répertoire du script
        if not os.path.exists(path):
            script_dir = os.path.dirname(os.path.abspath(__file__))
            abs_path = os.path.join(script_dir, path)
            if os.path.exists(abs_path):
                path = abs_path
    
    if not os.path.exists(path):
        raise FileNotFoundError(f"Fichier JSON introuvable: {path}")
    
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    out: List[str] = []
    if isinstance(data, list):
        for x in data:
            d = digits(str(x))
            # Accepter SIRET (14 chiffres) ou SIREN (9 chiffres)
            if len(d) == 14 or len(d) == 9:
                out.append(d)
    return out


def setup_driver(headless: bool = False) -> webdriver.Chrome:
    opts = Options()
    if headless:
        opts.add_argument("--headless=new")
        print("[SCRIPT] Mode headless activé - le navigateur ne sera pas visible", flush=True)
    else:
        print("[SCRIPT] Mode visible activé - le navigateur s'ouvrira normalement", flush=True)
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)
    # S'assurer que le navigateur reste ouvert même en cas d'erreur
    opts.add_experimental_option("detach", True)
    try:
        print("[SCRIPT] Installation/recherche de ChromeDriver...", flush=True)
        service = Service(ChromeDriverManager().install())
        print("[SCRIPT] ChromeDriver installé/trouvé", flush=True)
        print("[SCRIPT] Lancement du navigateur Chrome...", flush=True)
        driver = webdriver.Chrome(service=service, options=opts)
        print("[SCRIPT] Navigateur Chrome lancé avec succès", flush=True)
        driver.maximize_window()
        print("[SCRIPT] Fenêtre maximisée", flush=True)
        return driver
    except Exception as e:
        print(f"[SCRIPT] ERREUR lors de l'initialisation du navigateur: {e}", flush=True)
        import traceback
        print(traceback.format_exc(), flush=True)
        raise


def looks_like_login(driver: webdriver.Chrome) -> bool:
    p = (driver.page_source or "").lower()
    u = (driver.current_url or "").lower()
    return ("identifiant" in p and ("mot de passe" in p or "motdepasse" in p)) or ("authent" in u)


def has_no_habiliation(driver: webdriver.Chrome) -> bool:
    """Détecte si le message d'absence d'habilitation est présent"""
    p = driver.page_source or ""
    # Chercher le message d'habilitation (insensible à la casse)
    habilitation_keywords = [
        "vous n'avez aucune habilitation",
        "aucune habilitation",
        "gérer les services",
        "délégataire",
        "adhérer"
    ]
    p_lower = p.lower()
    # Le message doit contenir plusieurs mots-clés pour être sûr
    found_keywords = sum(1 for kw in habilitation_keywords if kw in p_lower)
    return found_keywords >= 2  # Au moins 2 mots-clés présents


def _click_first_by_keywords(driver: webdriver.Chrome, keywords: List[str]) -> bool:
    kw = [k.lower() for k in keywords]
    candidates = driver.find_elements(By.CSS_SELECTOR, "a, button, input[type='submit'], input[type='button'], input[type='image']")
    for el in candidates:
        try:
            txt = (el.text or "").strip().lower()
            val = (el.get_attribute("value") or "").strip().lower()
            title = (el.get_attribute("title") or "").strip().lower()
            aria = (el.get_attribute("aria-label") or "").strip().lower()
            blob = " ".join([txt, val, title, aria])
            if any(k in blob for k in kw) and el.is_displayed() and el.is_enabled():
                try:
                    el.click()
                except Exception:
                    driver.execute_script("arguments[0].click();", el)
                return True
        except Exception:
            continue
    return False


def _pick_siret_input(driver: webdriver.Chrome) -> Optional[webdriver.remote.webelement.WebElement]:
    inputs = driver.find_elements(By.CSS_SELECTOR, "input[type='text'], input[type='search'], input")
    for el in inputs:
        try:
            meta = " ".join([
                (el.get_attribute("name") or "").lower(),
                (el.get_attribute("id") or "").lower(),
                (el.get_attribute("placeholder") or "").lower(),
                (el.get_attribute("aria-label") or "").lower(),
            ])
            if ("siret" in meta or "siren" in meta) and el.is_displayed() and el.is_enabled():
                return el
        except Exception:
            continue
    for el in inputs:
        try:
            t = (el.get_attribute("type") or "").lower()
            if t == "password":
                continue
            if el.is_displayed() and el.is_enabled():
                return el
        except Exception:
            continue
    return None


def _click_dossier_in_list(driver: webdriver.Chrome, siret: str) -> bool:
    target = digits(siret)
    candidates = driver.find_elements(By.CSS_SELECTOR, "tr, li, div, section, article")
    for el in candidates:
        try:
            if target and target in digits(el.text):
                clickables = el.find_elements(By.CSS_SELECTOR, "a, button, input")
                for c in clickables:
                    try:
                        if c.is_displayed() and c.is_enabled():
                            c.click()
                            return True
                    except Exception:
                        continue
        except Exception:
            continue
    return False


def open_choisir_dossier(driver: webdriver.Chrome, wait: WebDriverWait) -> None:
    driver.get(ACCUEIL_URL)
    wait.until(lambda d: d.execute_script("return document.readyState") == "complete")
    time.sleep(1)

    # essayer depuis l'accueil
    contexts = [None] + driver.find_elements(By.TAG_NAME, "iframe")
    for ctx in contexts:
        try:
            driver.switch_to.default_content()
            if ctx is not None:
                driver.switch_to.frame(ctx)
                time.sleep(0.2)
            if _click_first_by_keywords(driver, ["choisir un dossier", "changer de dossier", "choix du dossier"]):
                time.sleep(2)
                driver.switch_to.default_content()
                return
        except Exception:
            continue

    driver.switch_to.default_content()
    driver.get(CHOISIR_DOSSIER_URL)
    try:
        wait.until(lambda d: d.execute_script("return document.readyState") == "complete")
    except Exception:
        pass
    time.sleep(1)


def choose_dossier_for_siret(driver: webdriver.Chrome, wait: WebDriverWait, siret: str) -> bool:
    open_choisir_dossier(driver, wait)

    contexts = [None] + driver.find_elements(By.TAG_NAME, "iframe")
    for ctx in contexts:
        try:
            driver.switch_to.default_content()
            if ctx is not None:
                driver.switch_to.frame(ctx)
                time.sleep(0.2)

            inp = _pick_siret_input(driver)
            if inp:
                inp.clear()
                inp.send_keys(siret)
                if _click_first_by_keywords(driver, ["valider", "rechercher", "ok", "accéder", "acceder", "continuer"]):
                    time.sleep(3)
                    driver.switch_to.default_content()
                    return True

            if _click_dossier_in_list(driver, siret):
                time.sleep(2)
                driver.switch_to.default_content()
                return True

        except Exception:
            continue

    driver.switch_to.default_content()
    save_debug_html(driver, f"choose_dossier_failed_{siret}")

    # Si --json-output est passé, on attend automatiquement 10 secondes
    # Sinon, on demande à l'utilisateur
    import sys
    if "--json-output" in sys.argv:
        print("⚠️ Sélection automatique impossible sur cette UI.")
        print("   ➜ Dans le navigateur, sélectionne le dossier à la main.")
        print("   Le script attendra 10 secondes, puis continuera automatiquement...")
        time.sleep(10)
    else:
        print("⚠️ Sélection automatique impossible sur cette UI.")
        print("   ➜ Dans le navigateur, sélectionne le dossier à la main,")
        input("   puis appuie sur ENTRÉE ici pour continuer... ")
    return True


def open_tva_from_accueil(driver: webdriver.Chrome, wait: WebDriverWait, siret: str) -> bool:
    driver.get(ACCUEIL_URL)
    wait.until(lambda d: d.execute_script("return document.readyState") == "complete")
    time.sleep(1)

    handles_before = set(driver.window_handles)
    contexts = [None] + driver.find_elements(By.TAG_NAME, "iframe")

    selectors: List[Tuple[str, str]] = [
        (By.PARTIAL_LINK_TEXT, "TVA"),
        (By.LINK_TEXT, "TVA"),
        (By.XPATH, "//a[contains(normalize-space(.), 'TVA')]"),
        (By.XPATH, "//a[contains(@title, 'TVA') or contains(@aria-label, 'TVA')]"),
        (By.XPATH, "//button[contains(normalize-space(.), 'TVA')]"),
    ]

    for ctx in contexts:
        try:
            driver.switch_to.default_content()
            if ctx is not None:
                driver.switch_to.frame(ctx)
                time.sleep(0.2)

            for by, sel in selectors:
                try:
                    el = WebDriverWait(driver, 3).until(EC.element_to_be_clickable((by, sel)))
                    el.click()
                    time.sleep(2)

                    handles_after = set(driver.window_handles)
                    new_handles = list(handles_after - handles_before)
                    if new_handles:
                        driver.switch_to.window(new_handles[0])
                        time.sleep(1)

                    driver.switch_to.default_content()
                    return True
                except Exception:
                    continue
        except Exception:
            continue

    driver.switch_to.default_content()
    save_debug_html(driver, f"tva_not_found_{siret}")
    return False


def click_declarer_if_present(driver: webdriver.Chrome, wait: WebDriverWait) -> None:
    """
    Étape manquante chez toi : sur la page TVA, il faut cliquer "Déclarer" / "Déclarer TVA"
    avant d'arriver à la page avec les informations (activité / E-Services / periodes).
    """
    # on scanne aussi les iframes (parfois le contenu est embedded)
    contexts = [None] + driver.find_elements(By.TAG_NAME, "iframe")
    for ctx in contexts:
        try:
            driver.switch_to.default_content()
            if ctx is not None:
                driver.switch_to.frame(ctx)
                time.sleep(0.2)

            # différents libellés possibles
            if _click_first_by_keywords(driver, ["déclarer tva", "declarer tva", "déclarer", "declarer"]):
                time.sleep(3)
                driver.switch_to.default_content()
                return
        except Exception:
            continue
    driver.switch_to.default_content()


def handle_activity_selection_and_eservices(driver: webdriver.Chrome, wait: WebDriverWait) -> None:
    """
    Comme dans tes scripts existants:
    - si page "Choisir une activité..." => radio name=idOcfi + bouton valider name=button.submitValider
    - puis bascule éventuelle sur nouvel onglet E-Services
    """
    time.sleep(1)
    src = driver.page_source or ""

    if "Choisir une activité pour déclarer la TVA" in src:
        # sélectionner activité
        try:
            radio = driver.find_element(By.CSS_SELECTOR, "input[type='radio'][name='idOcfi']")
            radio.click()
            time.sleep(0.2)
        except Exception:
            import sys
            if "--json-output" in sys.argv:
                print("➡ Merci de choisir une activité manuellement dans le navigateur.")
                print("   Le script attendra 10 secondes, puis continuera automatiquement...")
                time.sleep(10)
            else:
                print("➡ Merci de choisir une activité manuellement dans le navigateur,")
                input("   puis appuie sur ENTRÉE ici pour continuer... ")

        # cliquer valider
        handles_before = set(driver.window_handles)
        try:
            valider = driver.find_element(By.CSS_SELECTOR, "input[type='image'][name='button.submitValider']")
            try:
                valider.click()
            except Exception:
                driver.execute_script("arguments[0].click();", valider)
        except Exception:
            import sys
            if "--json-output" in sys.argv:
                print("➡ Merci de cliquer manuellement sur 'Valider' dans le navigateur.")
                print("   Le script attendra 10 secondes, puis continuera automatiquement...")
                time.sleep(10)
            else:
                print("➡ Merci de cliquer manuellement sur 'Valider' dans le navigateur,")
                input("   puis appuie sur ENTRÉE ici pour continuer... ")

        time.sleep(4)

        # nouvel onglet ?
        handles_after = set(driver.window_handles)
        new_handles = list(handles_after - handles_before)
        if new_handles:
            driver.switch_to.window(new_handles[-1])
            time.sleep(1)


def _extract_date_limite_from_periodes_table(driver: webdriver.Chrome) -> str:
    """
    Si la page E-Services affiche le tableau #periodes, on lit la colonne
    'date limite de dépôt' sur la première ligne.
    """
    try:
        table = driver.find_element(By.ID, "periodes")
    except Exception:
        return ""

    # headers
    headers = []
    try:
        ths = table.find_elements(By.CSS_SELECTOR, "thead th")
        if not ths:
            first_row = table.find_elements(By.CSS_SELECTOR, "tr")[0]
            ths = first_row.find_elements(By.CSS_SELECTOR, "th")
        headers = [h.text.strip().lower() for h in ths]
    except Exception:
        headers = []

    # trouver index de la colonne échéance
    idx = None
    for i, h in enumerate(headers):
        h_norm = " ".join(h.split())
        if ("date limite" in h_norm and ("dépôt" in h_norm or "depot" in h_norm)) or ("echeance" in h_norm) or ("échéance" in h_norm):
            idx = i
            break

    try:
        row = table.find_elements(By.CSS_SELECTOR, "tbody tr")[0]
        tds = row.find_elements(By.CSS_SELECTOR, "td")
        if idx is not None and 0 <= idx < len(tds):
            return tds[idx].text.strip()
    except Exception:
        pass

    return ""


def extract_date_limite(driver: webdriver.Chrome) -> str:
    # 1) table #periodes (le plus fiable)
    d = _extract_date_limite_from_periodes_table(driver)
    if d:
        return d

    # 2) fallback texte
    html = (driver.page_source or "").replace("\xa0", " ")
    m = re.search(
        r"date\s+limite\s+de\s+d[ée]p[ôo]t\s*[:\-]?\s*(\d{1,2}/\d{1,2}/\d{4})",
        html,
        re.IGNORECASE,
    )
    if m:
        return m.group(1)

    text = re.sub(r"<[^>]+>", " ", html)
    text = " ".join(text.split())
    m2 = re.search(r"(avant\s+le|au\s+plus\s+tard\s+le).{0,80}?(\d{1,2}/\d{1,2}/\d{4})", text, re.IGNORECASE)
    if m2:
        return m2.group(2)

    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sir", dest="sir_file", help="JSON liste de SIRET (14 chiffres) ou SIREN (9 chiffres)")
    ap.add_argument("--headless", action="store_true", help="Headless (déconseillé)")
    ap.add_argument("--json-output", action="store_true", help="Sauvegarder les résultats en JSON")
    args = ap.parse_args()

    sirets = SIRETS_DEFAULT
    if args.sir_file:
        sirets = load_sirets_from_json(args.sir_file) or []
    # Accepter SIRET (14 chiffres) ou SIREN (9 chiffres)
    sirets = [digits(s) for s in sirets if len(digits(s)) == 14 or len(digits(s)) == 9]
    if not sirets:
        print("❌ Aucun SIRET (14 chiffres) ou SIREN (9 chiffres) valide.")
        return
    
    # Supprimer les doublons (garder l'ordre)
    seen = set()
    sirets_unique = []
    for s in sirets:
        if s not in seen:
            seen.add(s)
            sirets_unique.append(s)
    
    # Afficher le nombre de doublons supprimés
    original_count = len(sirets)
    sirets = sirets_unique
    unique_count = len(sirets)
    
    if original_count > unique_count:
        print(f"[SCRIPT] {original_count - unique_count} doublon(s) supprimé(s) ({original_count} → {unique_count})", flush=True)
    
    print(f"[SCRIPT] {len(sirets)} SIRET/SIREN(s) unique(s) à traiter:", flush=True)
    for i, s in enumerate(sirets, 1):
        print(f"  {i}. {s}", flush=True)

    driver = setup_driver(headless=args.headless)
    wait = WebDriverWait(driver, 25)
    
    print(f"[SCRIPT] Navigateur initialisé (headless={args.headless})", flush=True)
    print(f"[SCRIPT] URL de départ: {START_URL}", flush=True)

    try:
        print("[SCRIPT] Ouverture de la page impots.gouv.fr...", flush=True)
        driver.get(START_URL)
        print(f"[SCRIPT] Page chargée: {driver.current_url}", flush=True)
        # Attendre un peu pour que le navigateur soit bien visible
        time.sleep(2)
        print("[SCRIPT] Navigateur ouvert et prêt. Vérifiez qu'il est visible sur votre écran.", flush=True)
        
        # Si --json-output est passé, on attend automatiquement 60 secondes pour la connexion
        # Sinon, on demande à l'utilisateur
        if args.json_output:
            print("➡️ Connecte-toi à impots.gouv (captcha/SMS) dans le navigateur qui s'est ouvert.", flush=True)
            print("   Le script attendra 60 secondes, puis continuera automatiquement...", flush=True)
            print("   Si le navigateur n'est pas visible, vérifiez qu'il n'est pas caché derrière d'autres fenêtres.", flush=True)
            time.sleep(60)
        else:
            print("➡️ Connecte-toi à impots.gouv (captcha/SMS), puis reviens ici et appuie sur ENTRÉE.")
            input()

        results: List[Dict[str, str]] = []

        for siret in sirets:
            print(f"\n===== SIRET {siret} =====", flush=True)

            if looks_like_login(driver):
                print("❌ Tu sembles être revenu sur la page de login. Reconnecte-toi puis relance.", flush=True)
                break

            # 1) choisir dossier
            choose_dossier_for_siret(driver, wait, siret)
            if looks_like_login(driver):
                print("❌ Session perdue (login).", flush=True)
                results.append({"siret": siret, "date_limite_depot": ""})
                continue
            
            # Vérifier si le message d'absence d'habilitation est présent
            time.sleep(1)  # Attendre un peu pour que la page se charge
            if has_no_habiliation(driver):
                print(f"⚠️ Aucune habilitation pour le SIRET {siret}. Passage au suivant.", flush=True)
                results.append({"siret": siret, "date_limite_depot": ""})
                # Revenir à l'accueil pour le prochain SIRET
                try:
                    driver.get(ACCUEIL_URL)
                    time.sleep(1)
                except Exception:
                    pass
                continue

            # 2) ouvrir TVA
            if not open_tva_from_accueil(driver, wait, siret):
                print("❌ TVA introuvable (debug sauvegardé).", flush=True)
                results.append({"siret": siret, "date_limite_depot": ""})
                continue
            
            # Vérifier à nouveau l'habilitation après avoir ouvert TVA
            time.sleep(1)
            if has_no_habiliation(driver):
                print(f"⚠️ Aucune habilitation pour le SIRET {siret} (après ouverture TVA). Passage au suivant.", flush=True)
                results.append({"siret": siret, "date_limite_depot": ""})
                # Revenir à l'accueil pour le prochain SIRET
                try:
                    driver.get(ACCUEIL_URL)
                    time.sleep(1)
                except Exception:
                    pass
                continue

            # 3) cliquer Déclarer si page intermédiaire
            click_declarer_if_present(driver, wait)
            
            # Vérifier l'habilitation après avoir cliqué sur Déclarer
            time.sleep(1)
            if has_no_habiliation(driver):
                print(f"⚠️ Aucune habilitation pour le SIRET {siret} (après Déclarer). Passage au suivant.", flush=True)
                results.append({"siret": siret, "date_limite_depot": ""})
                # Revenir à l'accueil pour le prochain SIRET
                try:
                    driver.get(ACCUEIL_URL)
                    time.sleep(1)
                except Exception:
                    pass
                continue

            # 4) activité + E-Services
            handle_activity_selection_and_eservices(driver, wait)
            
            # Vérifier l'habilitation après la sélection d'activité
            time.sleep(1)
            if has_no_habiliation(driver):
                print(f"⚠️ Aucune habilitation pour le SIRET {siret} (après sélection activité). Passage au suivant.", flush=True)
                results.append({"siret": siret, "date_limite_depot": ""})
                # Revenir à l'accueil pour le prochain SIRET
                try:
                    driver.get(ACCUEIL_URL)
                    time.sleep(1)
                except Exception:
                    pass
                continue

            # 5) extraire date limite
            time.sleep(2)
            date_limite = extract_date_limite(driver)

            if date_limite:
                print(f"✅ Date limite de dépôt : {date_limite}", flush=True)
            else:
                print("⚠️ Date limite non trouvée (debug sauvegardé).", flush=True)
                save_debug_html(driver, f"date_limite_not_found_{siret}")

            results.append({"siret": siret, "date_limite_depot": date_limite})

            # revenir sur l'accueil (et fermer onglet E-Services si besoin)
            try:
                if len(driver.window_handles) > 1:
                    main = driver.window_handles[0]
                    cur = driver.current_window_handle
                    if cur != main:
                        driver.close()
                        driver.switch_to.window(main)
            except Exception:
                pass

            driver.get(ACCUEIL_URL)
            time.sleep(1)

        print("\n📊 RÉCAP :")
        for r in results:
            print(r)
        
        # Sauvegarder les résultats en JSON si appelé depuis Flask
        import sys
        if "--json-output" in sys.argv:
            output_file = os.path.join(SCRIPT_DIR, "echeances_results.json")
            with open(output_file, 'w', encoding='utf-8') as f:
                json.dump(results, f, ensure_ascii=False, indent=2)
            print(f"\n✅ Résultats sauvegardés dans: {output_file}")
            # Aussi afficher en JSON pour que Flask puisse le parser
            print("\n=== JSON RESULTS ===")
            print(json.dumps(results, ensure_ascii=False, indent=2))
            print("=== END JSON ===")
        else:
            input("\nAppuie sur ENTRÉE pour fermer le navigateur... ")

    finally:
        # Ne pas fermer le navigateur automatiquement si --json-output est passé
        # pour permettre à l'utilisateur de voir ce qui s'est passé
        if not args.json_output:
            try:
                driver.quit()
            except Exception:
                pass
        else:
            print("[SCRIPT] Navigateur laissé ouvert pour inspection (--json-output activé)", flush=True)
            # Attendre un peu avant de terminer pour que l'utilisateur puisse voir le navigateur
            time.sleep(2)


if __name__ == "__main__":
    main()
