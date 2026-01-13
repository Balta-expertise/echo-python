#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Version API du script d'export des habilitations
Peut être appelée depuis le serveur Flask sans interaction utilisateur
"""

import os
import time
import logging
from datetime import datetime
from typing import Optional, Set, List

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager

# ─────────────────────────────────────────
# CONFIG
# ─────────────────────────────────────────
START_URL = "https://cfspro.impots.gouv.fr/"
ACCUEIL_URL = "https://cfspro.impots.gouv.fr/mire/accueil.do"

OUTPUT_DIR = os.path.abspath(os.path.dirname(__file__) or os.getcwd())

# (Optionnel) préremplissage login
IDENTIFIANT_IMPOTS = os.getenv("IDENTIFIANT_IMPOTS", "")
MOTDEPASSE_IMPOTS = os.getenv("MOTDEPASSE_IMPOTS", "")

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

# Pour manipuler les fichiers Excel
try:
    import pandas as pd
    PANDAS_AVAILABLE = True
except ImportError:
    PANDAS_AVAILABLE = False
    logger.warning("pandas non installé - impossible de supprimer la première ligne des fichiers Excel")


# ─────────────────────────────────────────
# Driver + download auto
# ─────────────────────────────────────────
def setup_driver(download_dir: str) -> webdriver.Chrome:
    opts = Options()
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    
    # Options pour empêcher la fermeture automatique de la page
    opts.add_argument("--disable-background-timer-throttling")
    opts.add_argument("--disable-backgrounding-occluded-windows")
    opts.add_argument("--disable-renderer-backgrounding")
    opts.add_argument("--disable-features=TranslateUI")
    opts.add_argument("--disable-ipc-flooding-protection")

    prefs = {
        "download.default_directory": download_dir,
        "download.prompt_for_download": False,
        "download.directory_upgrade": True,
        "safebrowsing.enabled": True,
        "profile.default_content_setting_values.notifications": 2,
        "profile.default_content_settings.popups": 0,
    }
    opts.add_experimental_option("prefs", prefs)

    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=opts)
    
    # Désactiver les timeouts pour permettre une connexion sans limite de temps
    driver.set_page_load_timeout(300)  # 5 minutes pour le chargement initial
    driver.implicitly_wait(0)  # Pas d'attente implicite - on gère manuellement
    
    driver.maximize_window()
    return driver


def try_prefill_login(driver: webdriver.Chrome) -> None:
    """Pré-remplit identifiant / mdp si renseignés."""
    if not IDENTIFIANT_IMPOTS or not MOTDEPASSE_IMPOTS:
        return

    for by, sel in [
        (By.ID, "identifiant"),
        (By.NAME, "identifiant"),
        (By.ID, "j_username"),
        (By.NAME, "j_username"),
    ]:
        try:
            field = WebDriverWait(driver, 2).until(EC.presence_of_element_located((by, sel)))
            field.clear()
            field.send_keys(IDENTIFIANT_IMPOTS)
            logger.info("Identifiant pré-rempli.")
            break
        except Exception:
            continue

    for by, sel in [
        (By.ID, "motdepasse"),
        (By.NAME, "motdepasse"),
        (By.ID, "j_password"),
        (By.NAME, "j_password"),
    ]:
        try:
            field = driver.find_element(by, sel)
            field.clear()
            field.send_keys(MOTDEPASSE_IMPOTS)
            logger.info("Mot de passe pré-rempli.")
            break
        except Exception:
            continue


def switch_to_new_window_if_any(driver: webdriver.Chrome, before_handles: List[str], wait_s: int = 8) -> None:
    """Si un nouvel onglet/fenêtre s'ouvre, bascule dessus."""
    end = time.time() + wait_s
    while time.time() < end:
        after = driver.window_handles
        new = [h for h in after if h not in before_handles]
        if new:
            driver.switch_to.window(new[-1])
            return
        time.sleep(0.2)


def list_downloaded_files(download_dir: str) -> Set[str]:
    exts = (".csv", ".xlsx", ".xls")
    return {
        os.path.join(download_dir, f)
        for f in os.listdir(download_dir)
        if f.lower().endswith(exts)
    }


def wait_for_download(download_dir: str, before: Set[str], timeout_s: int = 90) -> str:
    """Attend un nouveau fichier téléchargé + fin de .crdownload."""
    end = time.time() + timeout_s
    while time.time() < end:
        if any(f.lower().endswith(".crdownload") for f in os.listdir(download_dir)):
            time.sleep(0.4)
            continue

        now = list_downloaded_files(download_dir)
        new_files = [p for p in now if p not in before]
        if new_files:
            latest = max(new_files, key=lambda p: os.path.getmtime(p))
            time.sleep(0.8)
            return latest

        time.sleep(0.4)

    raise RuntimeError("Téléchargement non détecté (timeout).")


def remove_first_row_excel(file_path: str) -> None:
    """Supprime la première ligne d'un fichier Excel"""
    if not PANDAS_AVAILABLE:
        logger.warning("pandas non disponible - impossible de supprimer la première ligne")
        return
    
    try:
        # Lire le fichier Excel
        if file_path.lower().endswith('.xlsx'):
            df = pd.read_excel(file_path, engine='openpyxl')
        elif file_path.lower().endswith('.xls'):
            df = pd.read_excel(file_path, engine='xlrd')
        else:
            logger.warning(f"Format de fichier non supporté pour suppression ligne: {file_path}")
            return
        
        # Supprimer la première ligne si elle existe
        if len(df) > 0:
            df = df.iloc[1:].reset_index(drop=True)
            
            # Réécrire le fichier
            if file_path.lower().endswith('.xlsx'):
                df.to_excel(file_path, index=False, engine='openpyxl')
            else:
                df.to_excel(file_path, index=False, engine='xlrd')
            
            logger.info(f"Première ligne supprimée du fichier: {file_path}")
        else:
            logger.warning(f"Fichier vide, rien à supprimer: {file_path}")
    except Exception as e:
        logger.error(f"Erreur lors de la suppression de la première ligne: {e}")


def rename_download(src: str) -> str:
    """Renomme le fichier téléchargé avec un nom standardisé"""
    ext = os.path.splitext(src)[1].lower()
    today = datetime.now().strftime("%Y-%m-%d")
    
    # Gérer CSV, XLSX et XLS
    if not ext:
        # Si pas d'extension, essayer de la détecter
        if os.path.exists(src + '.xlsx'):
            ext = '.xlsx'
            src = src + '.xlsx'
        elif os.path.exists(src + '.csv'):
            ext = '.csv'
            src = src + '.csv'
        elif os.path.exists(src + '.xls'):
            ext = '.xls'
            src = src + '.xls'
    
    dst = os.path.join(OUTPUT_DIR, f"habilitations_impots_{today}{ext}")
    if os.path.exists(dst):
        hhmmss = datetime.now().strftime("%H%M%S")
        dst = os.path.join(OUTPUT_DIR, f"habilitations_impots_{today}_{hhmmss}{ext}")
    
    if os.path.exists(src):
        os.rename(src, dst)
        logger.info(f"Fichier renommé: {src} -> {dst}")
    else:
        logger.warning(f"Fichier source non trouvé: {src}")
        # Retourner le chemin même si le fichier n'existe pas encore
        dst = src
    
    return dst


def go_to_accueil(driver: webdriver.Chrome) -> None:
    driver.get(ACCUEIL_URL)
    WebDriverWait(driver, 15).until(lambda d: "accueil" in (d.current_url or "").lower())
    logger.info(f"OK accueil: {driver.current_url}")


def click_gerer_les_services(driver: webdriver.Chrome) -> None:
    before = driver.window_handles[:]
    link = WebDriverWait(driver, 15).until(
        EC.element_to_be_clickable((By.PARTIAL_LINK_TEXT, "Gérer les services"))
    )
    link.click()
    time.sleep(1.5)
    switch_to_new_window_if_any(driver, before, wait_s=8)
    WebDriverWait(driver, 15).until(lambda d: "opale_usager" in (d.current_url or "").lower())
    logger.info(f"OK opale_usager: {driver.current_url}")


def click_consulter_vos_services_habilitations(driver: webdriver.Chrome) -> None:
    before = driver.window_handles[:]
    candidates = [
        "Consulter vos services (habilitations)",
        "Consulter vos services",
        "habilitations",
    ]

    clicked = False
    for txt in candidates:
        try:
            el = WebDriverWait(driver, 8).until(
                EC.element_to_be_clickable((By.PARTIAL_LINK_TEXT, txt))
            )
            el.click()
            clicked = True
            break
        except Exception:
            continue

    if not clicked:
        try:
            el = WebDriverWait(driver, 8).until(
                EC.element_to_be_clickable((By.CSS_SELECTOR, "a[href*='GererHabilitation.do']"))
            )
            el.click()
            clicked = True
        except Exception:
            pass

    if not clicked:
        raise RuntimeError("Impossible de cliquer sur 'Consulter vos services (habilitations)'.")

    time.sleep(1.5)
    switch_to_new_window_if_any(driver, before, wait_s=10)
    WebDriverWait(driver, 15).until(lambda d: "GererHabilitation.do" in (d.current_url or ""))
    logger.info(f"OK page habilitations: {driver.current_url}")


def click_tout_telecharger(driver: webdriver.Chrome) -> str:
    before_dl = list_downloaded_files(OUTPUT_DIR)

    export_el = None
    try:
        export_el = WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, "a[href*='consulterHabilitationsSirenCsv.jsp']"))
        )
    except Exception:
        try:
            export_el = WebDriverWait(driver, 10).until(
                EC.element_to_be_clickable((By.XPATH, "//a[contains(., 'Tout télécharger') or contains(., 'Tout telecharger')]"))
            )
        except Exception:
            export_el = None

    if export_el is None:
        raise RuntimeError("Bouton/lien 'Tout télécharger' introuvable.")

    href = export_el.get_attribute("href") or ""
    if "consulterHabilitationsSirenCsv.jsp" in href:
        logger.info("Lien export détecté. Ouverture directe.")
        driver.get(href)
    else:
        logger.info("Clic sur 'Tout télécharger'.")
        export_el.click()

    downloaded = wait_for_download(OUTPUT_DIR, before_dl, timeout_s=120)
    final_path = rename_download(downloaded)
    
    # Supprimer la première ligne si c'est un fichier Excel
    if final_path.lower().endswith(('.xlsx', '.xls')):
        remove_first_row_excel(final_path)
    
    logger.info(f"Fichier export enregistré: {final_path}")
    return final_path


# ─────────────────────────────────────────
# FONCTION PRINCIPALE (appelable depuis API)
# ─────────────────────────────────────────
def export_habilitations():
    """Fonction principale pour l'export - peut être appelée depuis l'API"""
    driver = setup_driver(OUTPUT_DIR)
    try:
        driver.get(START_URL)
        time.sleep(4)
        
        # Afficher un message pour informer l'utilisateur
        print("\n" + "=" * 60)
        print("[TEMPS] CONNEXION À FAIRE DANS LE NAVIGATEUR")
        print("=" * 60)
        print("[NOTE] Prenez votre temps pour saisir vos identifiants")
        print("=" * 60)
        print("Le script va pré-remplir les champs dans 5 secondes...")
        print("Vous pouvez modifier les valeurs si nécessaire.")
        print("=" * 60 + "\n")
        
        # Attendre 5 secondes avant de pré-remplir pour laisser le temps à l'utilisateur
        time.sleep(5)
        
        try_prefill_login(driver)
        
        print("\n" + "=" * 60)
        print("[OK] Champs pré-remplis (vous pouvez les modifier si besoin)")
        print("=" * 60)
        print("[ETAPES] Étapes à suivre :")
        print("   1) Vérifiez/modifiez identifiant / mot de passe si nécessaire")
        print("   2) Résolvez le captcha")
        print("   3) Cliquez sur 'Connexion'")
        print("   4) Saisissez le code SMS si demandé")
        print("   5) Attendez d'être dans l'espace professionnel")
        print("=" * 60)
        print("[EN ATTENTE] Le script détecte automatiquement votre connexion...")
        print("    [TEMPS] AUCUNE LIMITE DE TEMPS - Prenez tout le temps necessaire")
        print("    Le script attendra indefiniment jusqu'a votre connexion")
        print("    Vous pouvez prendre 5 minutes, 10 minutes, 1 heure...")
        print("=" * 60 + "\n")

        # Attendre que l'utilisateur se connecte (vérifier si on est sur la page d'accueil)
        # Aucune limite de temps - l'utilisateur peut prendre tout le temps nécessaire
        logger.info("Attente de la connexion (aucune limite de temps)...")
        
        last_status_time = time.time()
        while True:  # Boucle infinie - pas de timeout
            try:
                # Vérifier que le driver est toujours actif
                try:
                    _ = driver.current_url
                except Exception as driver_error:
                    logger.error(f"Driver fermé ou inaccessible: {driver_error}")
                    print("\n[ERREUR] Le navigateur a été fermé. Veuillez relancer le script.")
                    raise RuntimeError("Le navigateur a été fermé")
                
                current_url = driver.current_url or ""
                page_source = driver.page_source.lower()
                
                # Vérifier si on est sur la page d'accueil (connecté)
                if ("accueil" in current_url.lower() or 
                    ("mire" in current_url.lower() and "accueil" in page_source) or
                    "espace professionnel" in page_source or
                    "choisir" in current_url.lower() and "dossier" in current_url.lower()):
                    logger.info(f"Connexion détectée ! URL: {current_url}")
                    print("\n[OK] Connexion détectée automatiquement !")
                    break
                
                # Vérifier si on est toujours sur la page de login
                if "cfspro.impots.gouv.fr" in current_url and "login" not in current_url.lower() and "/" != current_url.rstrip("/"):
                    # On n'est plus sur la page de login, probablement connecté
                    logger.info(f"Plus sur la page de login. URL: {current_url}")
                    print("\n[OK] Connexion détectée automatiquement !")
                    break
                
                # Afficher un message toutes les 30 secondes pour rassurer l'utilisateur
                current_time = time.time()
                if current_time - last_status_time >= 30:
                    print(f"[EN ATTENTE] Le script attend toujours votre connexion... ({time.strftime('%H:%M:%S')})")
                    last_status_time = current_time
                
                time.sleep(2)  # Vérifier toutes les 2 secondes
                
            except Exception as e:
                logger.warning(f"Erreur lors de la vérification de connexion: {e}")
                time.sleep(2)

        # Parcours strict
        go_to_accueil(driver)
        click_gerer_les_services(driver)
        click_consulter_vos_services_habilitations(driver)
        out_file = click_tout_telecharger(driver)

        return out_file

    finally:
        # Ne pas fermer le navigateur automatiquement, laisser l'utilisateur le faire
        # driver.quit()
        pass


if __name__ == "__main__":
    print("=" * 70)
    print("EXPORT HABILITATIONS (mode API)")
    print("=" * 70)
    print("Ce script est conçu pour être appelé depuis le serveur Flask.")
    print("Pour un usage direct, utilisez export_habilitations_impots.py")
    print("=" * 70)

