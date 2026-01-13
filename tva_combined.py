#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Script combiné : tva_full_automation_fonctions.py + impots_tva.py
Combinaison des fonctions Selenium (tva_full_automation_fonctions.py) et Playwright (impots_tva.py)
"""

# ============================================================================
# PARTIE 1 : CODE DE tva_full_automation_fonctions.py
# ============================================================================

import os
import re
import time
import base64
import logging
import asyncio
import random
from datetime import datetime, date
from typing import List, Dict, Any, Optional, Tuple
from collections import Counter
from pathlib import Path

import pandas as pd
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.common.exceptions import UnexpectedAlertPresentException, TimeoutException
from webdriver_manager.chrome import ChromeDriverManager
from playwright.async_api import async_playwright, BrowserContext, Page, TimeoutError as PlaywrightTimeoutError


# ─────────────────────────────────────────
# CONFIGURATION (tva_full_automation_fonctions.py)
# ─────────────────────────────────────────

IDENTIFIANT_IMPOTS = "comptabilite@balta-expertise.com"
MOTDEPASSE_IMPOTS = "Baltaexpertise75001!"

# [ATTENTION] SIREN = 9 chiffres uniquement
# Par défaut, liste vide - sera remplie depuis le fichier JSON ou la ligne de commande
SIRENS = []

# Fonction pour charger les SIREN depuis un fichier JSON
def load_sirens_from_file(file_path: str) -> List[str]:
    """Charge les SIREN depuis un fichier JSON"""
    try:
        import json
        with open(file_path, 'r', encoding='utf-8') as f:
            sirens = json.load(f)
            # S'assurer que c'est une liste
            if isinstance(sirens, list):
                # Nettoyer les SIREN (garder uniquement les chiffres, 9 caractères)
                cleaned = []
                for siren in sirens:
                    siren_clean = re.sub(r'\D', '', str(siren))
                    if len(siren_clean) == 9:
                        cleaned.append(siren_clean)
                return cleaned
            return []
    except Exception as e:
        logger.error(f"Erreur lors du chargement des SIREN depuis {file_path}: {e}")
        return []


# Fonction pour charger les SIREN depuis un fichier HTML (tableau clients)
def load_sirens_from_html(html_file_path: str) -> List[str]:
    """Charge les SIREN depuis un fichier HTML contenant un tableau de clients"""
    try:
        from bs4 import BeautifulSoup
        import json
        
        with open(html_file_path, 'r', encoding='utf-8') as f:
            html_content = f.read()
        
        sirens = []
        
        # Méthode 1 : Chercher dans le JavaScript (localStorage ou variable clients)
        # Chercher les patterns JavaScript qui contiennent les données clients
        js_patterns = [
            # Pattern pour JSON.parse(localStorage.getItem('clients'))
            (r'JSON\.parse\([^)]*localStorage\.getItem\([\'"]clients[\'"]\)[^)]*\)', True),
            # Pattern pour const parsedClients = JSON.parse(...)
            (r'const\s+parsedClients\s*=\s*JSON\.parse\(([^)]+)\)', False),
            # Pattern pour localStorage.setItem('clients', [...])
            (r'localStorage\.setItem\([\'"]clients[\'"],\s*(\[.*?\])', False),
            # Pattern pour const clients = [...]
            (r'const\s+clients\s*=\s*(\[.*?\]);', False),
            # Pattern pour let clients = [...]
            (r'let\s+clients\s*=\s*(\[.*?\]);', False),
            # Pattern pour var clients = [...]
            (r'var\s+clients\s*=\s*(\[.*?\]);', False),
            # Pattern pour clients = [...]
            (r'clients\s*=\s*(\[.*?\]);', False),
        ]
        
        for pattern, is_full_match in js_patterns:
            matches = re.finditer(pattern, html_content, re.DOTALL | re.IGNORECASE)
            for match in matches:
                try:
                    if is_full_match:
                        # Pour JSON.parse, extraire le contenu entre les parenthèses
                        full_match = match.group(0)
                        # Chercher le contenu JSON entre les parenthèses
                        json_match = re.search(r'JSON\.parse\(([^)]+)\)', full_match)
                        if json_match:
                            json_str = json_match.group(1).strip()
                            # Enlever les guillemets si présents
                            if json_str.startswith('"') and json_str.endswith('"'):
                                json_str = json_str[1:-1]
                            elif json_str.startswith("'") and json_str.endswith("'"):
                                json_str = json_str[1:-1]
                            # Décoder les échappements
                            json_str = json_str.encode().decode('unicode_escape')
                            clients_data = json.loads(json_str)
                        else:
                            continue
                    else:
                        # Essayer de parser le JSON directement
                        clients_json = match.group(1)
                        # Nettoyer le JSON (enlever les commentaires, etc.)
                        clients_json = re.sub(r'//.*?$', '', clients_json, flags=re.MULTILINE)
                        # Essayer de trouver un JSON valide dans la chaîne
                        # Chercher le premier [ et le dernier ] correspondant
                        bracket_start = clients_json.find('[')
                        if bracket_start == -1:
                            continue
                        bracket_count = 0
                        bracket_end = bracket_start
                        for i, char in enumerate(clients_json[bracket_start:], bracket_start):
                            if char == '[':
                                bracket_count += 1
                            elif char == ']':
                                bracket_count -= 1
                                if bracket_count == 0:
                                    bracket_end = i + 1
                                    break
                        if bracket_count == 0:
                            clients_json = clients_json[bracket_start:bracket_end]
                        clients_data = json.loads(clients_json)
                    
                    if isinstance(clients_data, list):
                        for client in clients_data:
                            if isinstance(client, dict):
                                siren = client.get('siren', '') or client.get('SIREN', '')
                                if siren:
                                    siren_clean = re.sub(r'\D', '', str(siren))
                                    if len(siren_clean) == 9:
                                        if siren_clean not in sirens:
                                            sirens.append(siren_clean)
                                    elif len(siren_clean) == 14:
                                        siren_from_siret = siren_clean[:9]
                                        if siren_from_siret not in sirens:
                                            sirens.append(siren_from_siret)
                        if sirens:
                            logger.info(f"{len(sirens)} SIREN trouvé(s) via JavaScript")
                            break
                except (json.JSONDecodeError, IndexError, AttributeError, UnicodeDecodeError) as e:
                    logger.debug(f"Erreur parsing JSON pour pattern {pattern[:30]}: {e}")
                    continue
        
        # Méthode 2 : Si pas trouvé dans JS, chercher dans les tableaux HTML
        if not sirens:
            soup = BeautifulSoup(html_content, 'html.parser')
            
            # Chercher spécifiquement le tableau adminTable
            admin_table = soup.find('table', id='adminTable')
            if admin_table:
                tbody = admin_table.find('tbody', id='adminBody')
                if tbody:
                    # Chercher les en-têtes
                    thead = admin_table.find('thead')
                    if thead:
                        headers = []
                        header_row = thead.find('tr')
                        if header_row:
                            for th in header_row.find_all(['th', 'td']):
                                headers.append(th.get_text(strip=True).lower())
                        
                        # Trouver l'index de la colonne SIREN
                        siren_col_idx = None
                        for idx, header in enumerate(headers):
                            if 'siren' in header:
                                siren_col_idx = idx
                                logger.info(f"Colonne SIREN trouvée à l'index {idx} dans adminTable")
                                break
                        
                        if siren_col_idx is not None:
                            rows = tbody.find_all('tr')
                            logger.info(f"  {len(rows)} ligne(s) trouvée(s) dans adminTable")
                            
                            for row in rows:
                                cells = row.find_all(['td', 'th'])
                                if len(cells) > siren_col_idx:
                                    siren_cell = cells[siren_col_idx]
                                    # Chercher dans les inputs si présents
                                    input_elem = siren_cell.find('input')
                                    if input_elem:
                                        siren_text = input_elem.get('value', '') or siren_cell.get_text(strip=True)
                                    else:
                                        siren_text = siren_cell.get_text(strip=True)
                                    
                                    if siren_text:
                                        siren_clean = re.sub(r'\D', '', siren_text)
                                        if len(siren_clean) == 9:
                                            if siren_clean not in sirens:
                                                sirens.append(siren_clean)
                                        elif len(siren_clean) == 14:
                                            siren_from_siret = siren_clean[:9]
                                            if siren_from_siret not in sirens:
                                                sirens.append(siren_from_siret)
            
            # Méthode 3 : Chercher dans tous les tableaux (fallback)
            if not sirens:
                tables = soup.find_all('table')
                logger.info(f"{len(tables)} tableau(x) trouvé(s) dans le fichier HTML")
                
                for table_idx, table in enumerate(tables):
                    # Chercher les en-têtes pour identifier la colonne SIREN/SIRET
                    thead = table.find('thead')
                    if not thead:
                        continue
                    
                    headers = []
                    header_row = thead.find('tr')
                    if header_row:
                        for th in header_row.find_all(['th', 'td']):
                            headers.append(th.get_text(strip=True).lower())
                    
                    # Trouver l'index de la colonne SIREN/SIRET
                    siren_col_idx = None
                    for idx, header in enumerate(headers):
                        if 'siren' in header or 'siret' in header:
                            siren_col_idx = idx
                            logger.info(f"Colonne SIREN/SIRET trouvée à l'index {idx} dans le tableau {table_idx + 1}: '{headers[idx]}'")
                            break
                    
                    if siren_col_idx is None:
                        continue
                    
                    # Extraire les SIREN depuis le tbody
                    tbody = table.find('tbody')
                    if not tbody:
                        continue
                    
                    rows = tbody.find_all('tr')
                    logger.info(f"  {len(rows)} ligne(s) trouvée(s) dans le tableau {table_idx + 1}")
                    
                    for row in rows:
                        cells = row.find_all(['td', 'th'])
                        if len(cells) > siren_col_idx:
                            siren_cell = cells[siren_col_idx]
                            # Chercher dans les inputs si présents
                            input_elem = siren_cell.find('input')
                            if input_elem:
                                siren_text = input_elem.get('value', '') or siren_cell.get_text(strip=True)
                            else:
                                siren_text = siren_cell.get_text(strip=True)
                            
                            if siren_text:
                                siren_clean = re.sub(r'\D', '', siren_text)
                                if len(siren_clean) == 9:  # SIREN = 9 chiffres
                                    if siren_clean not in sirens:
                                        sirens.append(siren_clean)
                                elif len(siren_clean) == 14:  # SIRET = 14 chiffres, extraire les 9 premiers
                                    siren_from_siret = siren_clean[:9]
                                    if siren_from_siret not in sirens:
                                        sirens.append(siren_from_siret)
        
        logger.info(f"{len(sirens)} SIREN unique(s) extrait(s) depuis le fichier HTML")
        return sirens
    
    except ImportError:
        logger.error("BeautifulSoup4 n'est pas installé. Installez-le avec: pip install beautifulsoup4")
        return []
    except Exception as e:
        logger.error(f"Erreur lors du chargement des SIREN depuis {html_file_path}: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return []


# Fonction pour récupérer le nom d'un client depuis le HTML par son SIREN
def get_client_name_from_html(html_file_path: str, siren: str) -> str:
    """
    Récupère le nom d'un client depuis le fichier HTML en cherchant dans les données JavaScript clients
    et dans le tableau HTML adminTable.
    Retourne une chaîne vide si le client n'est pas trouvé.
    """
    try:
        from bs4 import BeautifulSoup
        import json
        
        siren_clean = re.sub(r'\D', '', str(siren))
        if len(siren_clean) != 9:
            logger.debug(f"SIREN invalide pour recherche nom : {siren}")
            return ''
        
        with open(html_file_path, 'r', encoding='utf-8') as f:
            html_content = f.read()
        
        # Méthode 1 : Chercher dans le JavaScript (localStorage ou variable clients)
        js_patterns = [
            (r'JSON\.parse\([^)]*localStorage\.getItem\([\'"]clients[\'"]\)[^)]*\)', True),
            (r'const\s+parsedClients\s*=\s*JSON\.parse\(([^)]+)\)', False),
            (r'localStorage\.setItem\([\'"]clients[\'"],\s*(\[.*?\])', False),
            (r'const\s+clients\s*=\s*(\[.*?\]);', False),
            (r'let\s+clients\s*=\s*(\[.*?\]);', False),
            (r'var\s+clients\s*=\s*(\[.*?\]);', False),
            (r'clients\s*=\s*(\[.*?\]);', False),
        ]
        
        for pattern, is_full_match in js_patterns:
            matches = re.finditer(pattern, html_content, re.DOTALL | re.IGNORECASE)
            for match in matches:
                try:
                    if is_full_match:
                        full_match = match.group(0)
                        json_match = re.search(r'JSON\.parse\(([^)]+)\)', full_match)
                        if json_match:
                            json_str = json_match.group(1).strip()
                            if json_str.startswith('"') and json_str.endswith('"'):
                                json_str = json_str[1:-1]
                            elif json_str.startswith("'") and json_str.endswith("'"):
                                json_str = json_str[1:-1]
                            json_str = json_str.encode().decode('unicode_escape')
                            clients_data = json.loads(json_str)
                        else:
                            continue
                    else:
                        clients_json = match.group(1)
                        clients_json = re.sub(r'//.*?$', '', clients_json, flags=re.MULTILINE)
                        bracket_start = clients_json.find('[')
                        if bracket_start == -1:
                            continue
                        bracket_count = 0
                        bracket_end = bracket_start
                        for i, char in enumerate(clients_json[bracket_start:], bracket_start):
                            if char == '[':
                                bracket_count += 1
                            elif char == ']':
                                bracket_count -= 1
                                if bracket_count == 0:
                                    bracket_end = i + 1
                                    break
                        if bracket_count == 0:
                            clients_json = clients_json[bracket_start:bracket_end]
                            clients_data = json.loads(clients_json)
                        else:
                            continue
                    
                    # Chercher le client avec le SIREN correspondant
                    if isinstance(clients_data, list):
                        for client in clients_data:
                            if isinstance(client, dict):
                                client_siren = re.sub(r'\D', '', str(client.get('siren', '') or client.get('SIREN', '')))
                                if client_siren == siren_clean:
                                    # Essayer différentes clés pour le nom
                                    name = (client.get('name', '') or client.get('nom', '') or 
                                           client.get('Name', '') or client.get('Nom', '') or
                                           client.get('raisonSociale', '') or client.get('raison_sociale', ''))
                                    if name and str(name).strip():
                                        logger.debug(f"Nom trouvé via JavaScript pour SIREN {siren}: {name}")
                                        return str(name).strip()
                    
                except (json.JSONDecodeError, ValueError, AttributeError, UnicodeDecodeError) as e:
                    logger.debug(f"Erreur parsing JSON pour pattern {pattern[:30]}: {e}")
                    continue
        
        # Méthode 2 : Chercher dans le tableau HTML adminTable
        try:
            soup = BeautifulSoup(html_content, 'html.parser')
            
            # Chercher spécifiquement le tableau adminTable
            admin_table = soup.find('table', id='adminTable')
            if admin_table:
                tbody = admin_table.find('tbody', id='adminBody')
                if tbody:
                    # Chercher les en-têtes
                    thead = admin_table.find('thead')
                    if thead:
                        headers = []
                        header_row = thead.find('tr')
                        if header_row:
                            for th in header_row.find_all(['th', 'td']):
                                headers.append(th.get_text(strip=True).lower())
                        
                        # Trouver l'index de la colonne SIREN et de la colonne Nom
                        siren_col_idx = None
                        nom_col_idx = None
                        for idx, header in enumerate(headers):
                            if 'siren' in header:
                                siren_col_idx = idx
                            if 'nom' in header or 'name' in header or 'raison' in header:
                                nom_col_idx = idx
                        
                        if siren_col_idx is not None and nom_col_idx is not None:
                            rows = tbody.find_all('tr')
                            for row in rows:
                                cells = row.find_all(['td', 'th'])
                                if len(cells) > max(siren_col_idx, nom_col_idx):
                                    # Extraire le SIREN de la ligne
                                    siren_cell = cells[siren_col_idx]
                                    input_elem = siren_cell.find('input')
                                    if input_elem:
                                        siren_text = input_elem.get('value', '') or siren_cell.get_text(strip=True)
                                    else:
                                        siren_text = siren_cell.get_text(strip=True)
                                    
                                    siren_row_clean = re.sub(r'\D', '', str(siren_text))
                                    if siren_row_clean == siren_clean:
                                        # Trouvé ! Extraire le nom
                                        nom_cell = cells[nom_col_idx]
                                        input_elem_nom = nom_cell.find('input')
                                        if input_elem_nom:
                                            nom_text = input_elem_nom.get('value', '') or nom_cell.get_text(strip=True)
                                        else:
                                            nom_text = nom_cell.get_text(strip=True)
                                        
                                        if nom_text and str(nom_text).strip():
                                            logger.debug(f"Nom trouvé via tableau HTML pour SIREN {siren}: {nom_text}")
                                            return str(nom_text).strip()
            
            # Méthode 3 : Chercher dans tous les tableaux (fallback)
            tables = soup.find_all('table')
            for table in tables:
                thead = table.find('thead')
                if not thead:
                    continue
                
                headers = []
                header_row = thead.find('tr')
                if header_row:
                    for th in header_row.find_all(['th', 'td']):
                        headers.append(th.get_text(strip=True).lower())
                
                # Trouver les index des colonnes SIREN et Nom
                siren_col_idx = None
                nom_col_idx = None
                for idx, header in enumerate(headers):
                    if 'siren' in header or 'siret' in header:
                        siren_col_idx = idx
                    if 'nom' in header or 'name' in header or 'raison' in header:
                        nom_col_idx = idx
                
                if siren_col_idx is not None and nom_col_idx is not None:
                    tbody = table.find('tbody')
                    if tbody:
                        rows = tbody.find_all('tr')
                        for row in rows:
                            cells = row.find_all(['td', 'th'])
                            if len(cells) > max(siren_col_idx, nom_col_idx):
                                # Extraire le SIREN
                                siren_cell = cells[siren_col_idx]
                                input_elem = siren_cell.find('input')
                                if input_elem:
                                    siren_text = input_elem.get('value', '') or siren_cell.get_text(strip=True)
                                else:
                                    siren_text = siren_cell.get_text(strip=True)
                                
                                siren_row_clean = re.sub(r'\D', '', str(siren_text))
                                if siren_row_clean == siren_clean:
                                    # Trouvé ! Extraire le nom
                                    nom_cell = cells[nom_col_idx]
                                    input_elem_nom = nom_cell.find('input')
                                    if input_elem_nom:
                                        nom_text = input_elem_nom.get('value', '') or nom_cell.get_text(strip=True)
                                    else:
                                        nom_text = nom_cell.get_text(strip=True)
                                    
                                    if nom_text and str(nom_text).strip():
                                        logger.debug(f"Nom trouvé via tableau HTML (fallback) pour SIREN {siren}: {nom_text}")
                                        return str(nom_text).strip()
        
        except Exception as e:
            logger.debug(f"Erreur lors de la recherche dans le tableau HTML pour SIREN {siren}: {e}")
        
        logger.debug(f"Nom non trouvé pour SIREN {siren}")
        return ''
    
    except Exception as e:
        logger.debug(f"Erreur lors de la récupération du nom du client pour SIREN {siren}: {e}")
        return ''


# Fonction pour mettre à jour le fichier HTML avec les résultats
def update_html_with_results(html_file_path: str, results: List[Dict[str, Any]]) -> bool:
    """
    Met à jour le fichier HTML avec les résultats obtenus.
    Les résultats sont ajoutés au tableau suiviTable (tbody id="suiviTableBody").
    Le tableau HTML semble être généré dynamiquement, donc on ajoute simplement les lignes au tbody.
    """
    try:
        from bs4 import BeautifulSoup
        
        if not results:
            logger.warning("Aucun résultat à mettre à jour dans le HTML")
            return False
        
        # Lire le fichier HTML
        with open(html_file_path, 'r', encoding='utf-8') as f:
            html_content = f.read()
        
        soup = BeautifulSoup(html_content, 'html.parser')
        
        # Chercher le tbody du tableau suiviTable
        tbody = soup.find('tbody', id='suiviTableBody')
        if not tbody:
            # Fallback : chercher le tableau suiviTable puis son tbody
            table = soup.find('table', id='suiviTable')
            if table:
                tbody = table.find('tbody')
            if not tbody:
                logger.warning("Tbody suiviTableBody non trouvé dans le fichier HTML")
                return False
        
        # Supprimer toutes les lignes existantes avec data-tva-combined="true" avant d'ajouter les nouvelles
        existing_rows = tbody.find_all('tr', attrs={'data-tva-combined': 'true'})
        for row in existing_rows:
            row.decompose()
        logger.info(f"{len(existing_rows)} ligne(s) existante(s) avec data-tva-combined='true' supprimée(s)")
        
        # Extraire les données des résultats
        # Les clés peuvent varier selon ce que retourne download_all
        for result in results:
            tr = soup.new_tag('tr')
            # Marquer cette ligne comme ajoutée par tva_combined.py pour qu'elle ne soit pas écrasée
            tr['data-tva-combined'] = 'true'
            
            # Extraire les valeurs principales
            siren = result.get('siren', '')
            
            # Récupérer le nom de la société (à faire AVANT les autres extractions pour avoir le siren)
            nom_societe = ''
            if siren:
                nom_societe = get_client_name_from_html(html_file_path, siren)
                if nom_societe:
                    logger.info(f"Nom trouvé pour SIREN {siren}: {nom_societe}")
                else:
                    logger.warning(f"Nom non trouvé pour SIREN {siren}")
            else:
                logger.warning("SIREN vide, impossible de récupérer le nom")
            
            # Essayer différentes clés possibles pour la période (recherche case-insensitive)
            periode = None
            for key in result.keys():
                if key and ('période' in key.lower() or 'periode' in key.lower()) and key.lower() != 'siren':
                    periode = result.get(key, '')
                    break
            if not periode:
                periode = result.get('Période déclarée') or result.get('Période') or result.get('periode') or ''
            
            # Essayer différentes clés possibles pour la date de dépôt (recherche case-insensitive)
            # Priorité aux colonnes avec "date" ET "dépôt"/"depot"
            date_depot = None
            for key in result.keys():
                key_lower = key.lower() if key else ''
                if key and 'date' in key_lower and ('dépôt' in key_lower or 'depot' in key_lower):
                    date_depot = result.get(key, '')
                    break
            if not date_depot:
                date_depot = (result.get('Date de dépôt') or result.get('Date dépôt') or 
                             result.get('date_depot') or result.get('Date de dépôt') or '')
            
            # Essayer différentes clés possibles pour le statut (recherche case-insensitive)
            statut = None
            for key in result.keys():
                if key and 'statut' in key.lower():
                    statut = result.get(key, '')
                    break
            if not statut:
                statut = result.get('Statut') or result.get('statut') or ''
            
            # Essayer différentes clés possibles pour le régime (recherche case-insensitive)
            regime = None
            for key in result.keys():
                if key and ('régime' in key.lower() or 'regime' in key.lower()):
                    regime = result.get(key, '')
                    break
            if not regime:
                regime = result.get('Régime') or result.get('régime') or result.get('Regime') or ''
            
            # Essayer différentes clés possibles pour le montant à payer (recherche case-insensitive)
            montant = None
            for key in result.keys():
                key_lower = key.lower() if key else ''
                if key and (('montant' in key_lower and 'payer' in key_lower) or 
                          ('montant' in key_lower and ('crédit' in key_lower or 'credit' in key_lower))):
                    montant = result.get(key, '')
                    break
            if not montant:
                montant = (result.get('Montant à payer') or result.get('Montant à payer et/ou crédit de TVA') or
                          result.get('montant_a_payer') or result.get('Montant') or '')
            
            # Créer les cellules dans l'ordre : SIREN, Nom société, Période, Date dépôt, Statut, Régime, Montant à payer
            # Ajouter SIREN (colonne 0)
            td_siren = soup.new_tag('td')
            td_siren.string = str(siren) if siren else ''
            tr.append(td_siren)
            
            # Ajouter Nom société (colonne 1)
            td_nom = soup.new_tag('td')
            td_nom.string = str(nom_societe) if nom_societe else ''
            tr.append(td_nom)
            
            # Ajouter Période (colonne 2)
            td_periode = soup.new_tag('td')
            td_periode.string = str(periode) if periode else ''
            tr.append(td_periode)
            
            # Ajouter Date de dépôt (colonne 3)
            td_date = soup.new_tag('td')
            td_date.string = str(date_depot) if date_depot else ''
            tr.append(td_date)
            
            # Ajouter Statut (colonne 4)
            td_statut = soup.new_tag('td')
            td_statut.string = str(statut) if statut else ''
            tr.append(td_statut)
            
            # Ajouter Régime (colonne 5)
            td_regime = soup.new_tag('td')
            td_regime.string = str(regime) if regime else ''
            tr.append(td_regime)
            
            # Ajouter Montant à payer (colonne 6)
            td_montant = soup.new_tag('td')
            td_montant.string = str(montant) if montant else ''
            tr.append(td_montant)
            
            tbody.append(tr)
        
        # Sauvegarder le fichier HTML mis à jour
        # Utiliser prettify pour conserver le formatage
        with open(html_file_path, 'w', encoding='utf-8') as f:
            # Note: prettify peut modifier légèrement le HTML, mais c'est généralement acceptable
            f.write(str(soup))
        
        # Vérifier que les données ont bien été écrites
        with open(html_file_path, 'r', encoding='utf-8') as f:
            html_check = f.read()
            soup_check = BeautifulSoup(html_check, 'html.parser')
            tbody_check = soup_check.find('tbody', id='suiviTableBody')
            if tbody_check:
                rows_check = tbody_check.find_all('tr')
                logger.info(f"✓ {len(results)} résultat(s) ajouté(s) au fichier HTML : {html_file_path}")
                logger.info(f"  Vérification : {len(rows_check)} ligne(s) trouvée(s) dans suiviTableBody après écriture")
                logger.info(f"  ⚠ IMPORTANT : Rechargez la page HTML dans votre navigateur (F5 ou Ctrl+R) pour voir les résultats dans 'Synthèse TVA Combined'")
            else:
                logger.warning("⚠ Tbody suiviTableBody non trouvé après écriture")
        
        return True
    
    except ImportError:
        logger.error("BeautifulSoup4 n'est pas installé. Installez-le avec: pip install beautifulsoup4")
        return False
    except Exception as e:
        logger.error(f"Erreur lors de la mise à jour du fichier HTML : {e}")
        import traceback
        logger.error(traceback.format_exc())
        return False


# Page de saisie dossier
SIREN_PAGE_URL = "https://cfspro.impots.gouv.fr/mire/afficherChoisirDossier.do?action=choixDossier&idth=dossier1"

OUTPUT_DIR = os.path.abspath(os.path.dirname(__file__) or os.getcwd())
PDF_DIR = os.path.join(OUTPUT_DIR, "pdf_tva")
os.makedirs(PDF_DIR, exist_ok=True)

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)


# ─────────────────────────────────────────
# OUTILS (tva_full_automation_fonctions.py)
# ─────────────────────────────────────────

def make_safe_filename(name: str) -> str:
    name = (name or "").strip().replace(" ", "_")
    return re.sub(r"[^A-Za-z0-9_.-]", "", name)

def parse_date(date_text: str) -> str:
    date_text = (date_text or "").strip()
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d %m %Y"):
        try:
            d = datetime.strptime(date_text, fmt)
            return d.strftime("%Y-%m-%d")
        except Exception:
            continue
    return ""

def extract_echeance(text: str) -> str:
    """
    Fallback: extrait une date depuis un texte libre (ex: 'Déposer avant le 24/12/2025')
    """
    if not text:
        return ""

    t = " ".join(text.replace("\xa0", " ").split())
    candidates = re.findall(r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b", t)
    if not candidates:
        return ""

    t_low = t.lower()
    keywords = ["avant le", "au plus tard", "echeance", "échéance", "limite", "date limite"]

    best = None
    for d in candidates:
        pos = t_low.find(d.lower())
        if pos == -1:
            continue
        window = t_low[max(0, pos - 25): pos + 25]
        if any(k in window for k in keywords):
            best = d

    if best is None:
        best = candidates[0]

    return parse_date(best)

def normalize_periode(periode_text: str) -> Optional[str]:
    """
    Normalise la période au format AAAA-MM (ex: Novembre 2025 -> 2025-11)
    """
    import unicodedata

    brut = (periode_text or "").strip()
    txt = brut.replace("\xa0", " ").strip().lower()
    txt = "".join(c for c in unicodedata.normalize("NFD", txt) if unicodedata.category(c) != "Mn")

    mois_fr = {
        "janv": "01", "janvier": "01",
        "fevr": "02", "fevrier": "02",
        "mars": "03",
        "avr": "04", "avril": "04",
        "mai": "05",
        "juin": "06",
        "juil": "07", "juillet": "07",
        "aout": "08",
        "sept": "09", "septembre": "09",
        "oct": "10", "octobre": "10",
        "nov": "11", "novembre": "11",
        "dec": "12", "decembre": "12",
    }

    # "Novembre 2025"
    m = re.search(r"([a-z]+)\s+(\d{4})", txt)
    if m:
        mois_nom = m.group(1)
        annee = m.group(2)
        mois_num = None
        for cle, num in mois_fr.items():
            if mois_nom.startswith(cle):
                mois_num = num
                break
        if mois_num:
            return f"{annee}-{mois_num}"

    # 2025-11 ou 2025/11
    m = re.search(r"(\d{4})[-/](\d{2})", brut)
    if m:
        return f"{m.group(1)}-{m.group(2)}"

    # 11/2025 ou 11-2025
    m = re.search(r"(\d{2})[-/](\d{4})", brut)
    if m:
        return f"{m.group(2)}-{m.group(1)}"

    return None

def determine_periodicite(periodes_text: List[str]) -> str:
    """
    Détecte la périodicité en analysant le texte brut des périodes.
    Si le texte contient "année" ou "annee" => annuelle
    Si le texte contient "trimestre" => trimestrielle
    Sinon, essaie de détecter via les écarts entre périodes normalisées.
    """
    if not periodes_text:
        return "indeterminee"
    
    # Normaliser le texte pour la recherche (minuscules, sans accents)
    import unicodedata
    periodes_lower = []
    for p in periodes_text:
        if not p:
            continue
        # Normaliser les accents
        p_norm = "".join(c for c in unicodedata.normalize("NFD", p.lower()) if unicodedata.category(c) != "Mn")
        periodes_lower.append(p_norm)
    
    # Détection par mots-clés dans le texte (normalisé sans accents)
    has_annee = False
    has_trimestre = False
    
    for p_text in periodes_lower:
        if "annee" in p_text:
            has_annee = True
        if "trimestre" in p_text:
            has_trimestre = True
    
    # Priorité : si on trouve "année" => annuelle
    if has_annee:
        return "annuelle"
    
    # Si on trouve "trimestre" => trimestrielle
    if has_trimestre:
        return "trimestrielle"
    
    # Fallback : essayer de détecter via les écarts entre périodes normalisées
    periodes_norm = []
    for p_text in periodes_text:
        if p_text:
            p_norm = normalize_periode(p_text)
            if p_norm and re.match(r"^\d{4}-\d{2}$", p_norm):
                periodes_norm.append(p_norm)
    
    if len(periodes_norm) < 2:
        return "indeterminee"
    
    def idx(p: str) -> int:
        y, m = p.split("-")
        return int(y) * 12 + int(m)
    
    periodes_sorted = sorted(set(periodes_norm))
    diffs = [idx(periodes_sorted[i]) - idx(periodes_sorted[i-1]) for i in range(1, len(periodes_sorted))]
    diffs = [d for d in diffs if d > 0]
    
    if not diffs:
        return "indeterminee"
    
    c = Counter(diffs)
    most_common_diff = c.most_common(1)[0][0]
    
    if most_common_diff == 1:
        return "mensuelle"
    elif most_common_diff == 3:
        return "trimestrielle"
    elif most_common_diff == 12:
        return "annuelle"
    else:
        return "indeterminee"

def prochaine_echeance(rows: List[Dict[str, Any]]) -> str:
    """Retourne la date d'échéance la plus proche (future) pour les lignes 'À déposer'."""
    if not rows:
        return ""

    def to_date(s: str) -> Optional[date]:
        if not s:
            return None
        try:
            return datetime.strptime(s, "%Y-%m-%d").date()
        except:
            return None

    aujourdhui = date.today()
    futures = []
    for r in rows:
        if r.get("statut") == "À déposer":
            e = r.get("echeance", "")
            d = to_date(e)
            if d and d >= aujourdhui:
                futures.append(d)

    if not futures:
        return ""
    return min(futures).strftime("%Y-%m-%d")

def build_header_index_map(table) -> dict:
    """Construit un mapping {nom_colonne: index} depuis le thead."""
    header_map = {}
    try:
        thead = table.find_element(By.CSS_SELECTOR, "thead")
        headers = thead.find_elements(By.CSS_SELECTOR, "th, td")
        for idx, h in enumerate(headers):
            text = (h.text or "").strip().lower()
            if text:
                header_map[text] = idx
    except Exception:
        pass
    return header_map

def get_cell_text_by_header(row, header_map: dict, *must_contain: str) -> str:
    """Retourne le texte d'une cellule en cherchant par nom de colonne (header)."""
    cells = row.find_elements(By.CSS_SELECTOR, "td")
    for header_name, idx in header_map.items():
        if all(keyword.lower() in header_name for keyword in must_contain):
            if idx < len(cells):
                try:
                    return cells[idx].text.strip()
                except Exception:
                    pass
    return ""


# ─────────────────────────────────────────
# CLASSE PRINCIPALE (tva_full_automation_fonctions.py)
# ─────────────────────────────────────────

class TVAAutomation:
    def __init__(self, headless: bool = False) -> None:
        self.headless = headless
        self.driver: Optional[webdriver.Chrome] = None
        self.results: List[Dict[str, Any]] = []

        # stockage par siren pour périodicité/échéance
        self.by_siren_rows: Dict[str, List[Dict[str, Any]]] = {}
        # stockage de toutes les périodes extraites (texte brut) pour déterminer la périodicité
        self.by_siren_all_periodes: Dict[str, List[str]] = {}

    def setup_driver(self) -> bool:
        try:
            chrome_options = Options()
            if self.headless:
                chrome_options.add_argument("--headless=new")
            chrome_options.add_argument("--no-sandbox")
            chrome_options.add_argument("--disable-dev-shm-usage")
            chrome_options.add_argument("--disable-blink-features=AutomationControlled")
            chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
            chrome_options.add_experimental_option("useAutomationExtension", False)
            
            # Options pour empêcher la fermeture automatique de la page
            chrome_options.add_argument("--disable-background-timer-throttling")
            chrome_options.add_argument("--disable-backgrounding-occluded-windows")
            chrome_options.add_argument("--disable-renderer-backgrounding")
            chrome_options.add_argument("--disable-features=TranslateUI")
            chrome_options.add_argument("--disable-ipc-flooding-protection")
            
            # Préférences pour garder la session active
            prefs = {
                "profile.default_content_setting_values.notifications": 2,
                "profile.default_content_settings.popups": 0,
            }
            chrome_options.add_experimental_option("prefs", prefs)

            service = Service(ChromeDriverManager().install())
            self.driver = webdriver.Chrome(service=service, options=chrome_options)
            
            # Désactiver les timeouts pour permettre une connexion sans limite de temps
            self.driver.set_page_load_timeout(300)  # 5 minutes pour le chargement initial
            self.driver.implicitly_wait(0)  # Pas d'attente implicite - on gère manuellement
            
            self.driver.maximize_window()
            logger.info("Driver Chrome initialisé.")
            return True
        except Exception as e:
            logger.error(f"Erreur init driver: {e}")
            return False

    def login_semi_auto(self, identifiant: str, mot_de_passe: str) -> bool:
        """
        Ouvre la page, pré-remplit id/mdp (si possible), puis tu fais captcha/sms/clic.
        """
        if self.driver is None:
            raise RuntimeError("Driver non initialisé")
        try:
            print("[ETAPES] Ouverture de la page de connexion...")
            logger.info("Ouverture de la page de connexion")
            self.driver.get("https://cfspro.impots.gouv.fr/")
            print("[ETAPES] Page chargée, attente du chargement complet...")
            time.sleep(3)

            try:
                identifiant_field = WebDriverWait(self.driver, 10).until(
                    EC.presence_of_element_located((By.ID, "identifiant"))
                )
                identifiant_field.clear()
                identifiant_field.send_keys(identifiant)
                print("[ETAPES] Identifiant pré-rempli")
                logger.info("Identifiant pré-rempli")
            except Exception as e:
                print(f"[INFO] Impossible de pré-remplir l'identifiant automatiquement: {e}")
                logger.warning(f"Impossible de pré-remplir l'identifiant: {e}")

            try:
                password_field = self.driver.find_element(By.ID, "motdepasse")
                password_field.clear()
                password_field.send_keys(mot_de_passe)
                print("[ETAPES] Mot de passe pré-rempli")
                logger.info("Mot de passe pré-rempli")
            except Exception as e:
                print(f"[INFO] Impossible de pré-remplir le mot de passe automatiquement: {e}")
                logger.warning(f"Impossible de pré-remplir le mot de passe: {e}")

            print("[ETAPES] Connexion semi-automatique:")
            print("   1. Vérifiez que l'identifiant et le mot de passe sont correctement remplis")
            print("   2. Résolvez le captcha si présent")
            print("   3. Saisissez le code SMS si demandé")
            print("   4. Cliquez sur le bouton de connexion")
            print("[ETAPES] Une fois connecté, le script continuera automatiquement...")
            
            # Attendre que l'utilisateur soit connecté (détection de la présence d'un lien "Compte fiscal" ou équivalent)
            max_wait_time = 300  # 5 minutes maximum
            start_time = time.time()
            while time.time() - start_time < max_wait_time:
                try:
                    # Vérifier si on est connecté en cherchant des éléments typiques de la page d'accueil connectée
                    page_source = self.driver.page_source.lower()
                    if "compte fiscal" in page_source or "choisir un dossier" in page_source or "espace professionnel" in page_source:
                        # Vérifier qu'on n'est plus sur la page de connexion
                        if "identifiant" not in page_source or "mot de passe" not in page_source:
                            print("[ETAPES] Connexion détectée, poursuite de l'automatisation...")
                            logger.info("Connexion détectée")
                            time.sleep(2)  # Délai supplémentaire pour s'assurer que la page est complètement chargée
                            return True
                except Exception:
                    pass
                time.sleep(2)
            
            print("[ERREUR] Timeout lors de l'attente de la connexion")
            logger.error("Timeout lors de l'attente de la connexion")
            return False

        except Exception as e:
            logger.error(f"Erreur login_semi_auto: {e}")
            return False

    def select_siren(self, siren: str) -> bool:
        """
        SIREN 9 chiffres : ouvre page et tente de remplir/valider.
        Si échec, laisse la main.
        """
        if self.driver is None:
            raise RuntimeError("Driver non initialisé")

        siren = re.sub(r"\D+", "", siren or "")
        if len(siren) != 9:
            logger.warning(f"SIREN invalide (9 chiffres requis) : {siren}")
            return False

        logger.info(f"Sélection du SIREN {siren}...")
        self.driver.get(SIREN_PAGE_URL)
        # Attendre que la page soit chargée
        WebDriverWait(self.driver, 10).until(lambda d: d.execute_script("return document.readyState") == "complete")
        time.sleep(0.5)  # Réduit de 3 à 0.5 seconde

        champs = self.driver.find_elements(By.CSS_SELECTOR, "input[type='text'], input[type='search'], input")
        champ = None
        for c in champs:
            try:
                name = (c.get_attribute("name") or "").lower()
                _id = (c.get_attribute("id") or "").lower()
                ph = (c.get_attribute("placeholder") or "").lower()
                aria = (c.get_attribute("aria-label") or "").lower()
                if "siren" in (name + " " + _id + " " + ph + " " + aria) or "siret" in (name + " " + _id + " " + ph + " " + aria):
                    champ = c
                    break
            except Exception:
                continue

        if not champ:
            logger.warning(f"Champ SIREN introuvable automatiquement. Tentative de recherche alternative...")
            # Essayer d'autres méthodes de recherche
            try:
                # Chercher par placeholder ou label
                champ = self.driver.find_element(By.XPATH, "//input[contains(@placeholder, 'SIREN') or contains(@placeholder, 'SIRET')]")
            except:
                try:
                    # Chercher par label associé
                    champ = self.driver.find_element(By.XPATH, "//label[contains(text(), 'SIREN') or contains(text(), 'SIRET')]/following-sibling::input | //label[contains(text(), 'SIREN') or contains(text(), 'SIRET')]/../input")
                except:
                    try:
                        # Chercher n'importe quel input de type text dans un formulaire
                        champ = self.driver.find_element(By.CSS_SELECTOR, "form input[type='text']")
                    except:
                        logger.error(f"Impossible de trouver le champ SIREN. Passage au SIREN suivant.")
                        return False
            
            if champ:
                logger.info("Champ SIREN trouvé avec méthode alternative.")
            else:
                logger.error(f"Impossible de trouver le champ SIREN. Passage au SIREN suivant.")
                return False

        champ.clear()
        champ.send_keys(siren)

        boutons = self.driver.find_elements(By.CSS_SELECTOR, "input[type='submit'], input[type='image'], button")
        cible = None
        keywords = ["valider", "rechercher", "ok", "accéder", "acceder"]
        for b in boutons:
            try:
                text = (b.text or "").lower()
                value = (b.get_attribute("value") or "").lower()
                title = (b.get_attribute("title") or "").lower()
                alt = (b.get_attribute("alt") or "").lower()
                if any(k in text for k in keywords) or any(k in value for k in keywords) or any(k in title for k in keywords) or any(k in alt for k in keywords):
                    cible = b
                    break
            except Exception:
                continue

        if not cible:
            logger.warning("Bouton valider introuvable. Tentative de recherche alternative...")
            # Attendre un peu et réessayer avec d'autres sélecteurs
            time.sleep(2)
            try:
                # Essayer de trouver n'importe quel bouton visible
                boutons = self.driver.find_elements(By.CSS_SELECTOR, "input[type='submit'], input[type='image'], button, input[type='button']")
                for b in boutons:
                    try:
                        if b.is_displayed() and b.is_enabled():
                            b.click()
                            logger.info("Bouton de validation trouvé et cliqué avec méthode alternative.")
                            WebDriverWait(self.driver, 10).until(lambda d: d.execute_script("return document.readyState") == "complete")
                            time.sleep(1)
                            return True
                    except:
                        continue
            except:
                pass
            
            logger.error("Impossible de trouver le bouton de validation. Passage au SIREN suivant.")
            return False

        try:
            cible.click()
            # Attendre que la page suivante se charge
            WebDriverWait(self.driver, 10).until(lambda d: d.execute_script("return document.readyState") == "complete")
            time.sleep(1)  # Réduit de 4 à 1 seconde
            return True
        except Exception as e:
            logger.warning(f"Erreur lors du clic sur le bouton: {e}. Tentative alternative...")
            # Réessayer avec JavaScript
            try:
                self.driver.execute_script("arguments[0].click();", cible)
                WebDriverWait(self.driver, 10).until(lambda d: d.execute_script("return document.readyState") == "complete")
                time.sleep(1)
                logger.info("Clic réussi avec JavaScript.")
                return True
            except Exception as e2:
                logger.error(f"Impossible de cliquer sur le bouton même avec JavaScript: {e2}. Passage au SIREN suivant.")
                return False

    def navigate_to_tva_eservices(self) -> Optional[str]:
        """
        Va sur TVA + activité + bascule E-Services.
        """
        if self.driver is None:
            raise RuntimeError("Driver non initialisé")

        logger.info("Navigation vers TVA...")
        # Attendre que la page soit chargée
        WebDriverWait(self.driver, 10).until(lambda d: d.execute_script("return document.readyState") == "complete")
        time.sleep(0.5)  # Réduit de 2 à 0.5 seconde
        
        # Récupérer le page_source en gérant les alertes
        try:
            src = self.driver.page_source
        except UnexpectedAlertPresentException as e:
            # Gérer l'alerte de surcharge
            try:
                alert = self.driver.switch_to.alert
                alert_text = alert.text
                logger.warning(f"Alerte détectée lors de la récupération de page_source: {alert_text}")
                
                if "E02" in alert_text or "très sollicité" in alert_text.lower():
                    logger.warning("Service impots.gouv surchargé (E02). Fermeture de l'alerte et attente de 60 secondes...")
                    alert.accept()
                    time.sleep(60)
                    # Réessayer de récupérer le page_source
                    try:
                        src = self.driver.page_source
                    except UnexpectedAlertPresentException:
                        logger.error("Toujours en erreur après l'attente. Impossible de continuer.")
                        return None
                else:
                    alert.accept()
                    time.sleep(2)
                    src = self.driver.page_source
            except Exception as alert_error:
                logger.error(f"Erreur lors de la gestion de l'alerte: {alert_error}")
                return None

        if "Choisir une activité pour déclarer la TVA" not in src:
            # Essayer plusieurs sélecteurs pour trouver le lien TVA
            tva_link = None
            tva_selectors = [
                (By.PARTIAL_LINK_TEXT, "TVA"),
                (By.LINK_TEXT, "TVA"),
                (By.XPATH, "//a[contains(text(), 'TVA')]"),
                (By.XPATH, "//a[contains(translate(text(), 'TVATVA', 'tvatva'), 'tva')]"),
                (By.CSS_SELECTOR, "a[href*='tva']"),
                (By.CSS_SELECTOR, "a[href*='TVA']"),
            ]
            
            for selector_type, selector_value in tva_selectors:
                try:
                    tva_link = WebDriverWait(self.driver, 5).until(
                        EC.element_to_be_clickable((selector_type, selector_value))
                    )
                    logger.info(f"Lien TVA trouvé avec sélecteur : {selector_type}={selector_value}")
                    break
                except Exception:
                    continue
            
            if not tva_link:
                logger.warning("Lien TVA introuvable avec tous les sélecteurs")
                return None
            
            try:
                tva_link.click()
                WebDriverWait(self.driver, 10).until(lambda d: d.execute_script("return document.readyState") == "complete")
                time.sleep(0.5)  # Réduit de 3 à 0.5 seconde
                
                # Récupérer le page_source en gérant les alertes
                try:
                    src = self.driver.page_source
                except UnexpectedAlertPresentException as e:
                    try:
                        alert = self.driver.switch_to.alert
                        alert_text = alert.text
                        logger.warning(f"Alerte détectée: {alert_text}")
                        
                        if "E02" in alert_text or "très sollicité" in alert_text.lower():
                            logger.warning("Service impots.gouv surchargé (E02). Fermeture de l'alerte et attente de 60 secondes...")
                            alert.accept()
                            time.sleep(60)
                            try:
                                src = self.driver.page_source
                            except UnexpectedAlertPresentException:
                                logger.error("Toujours en erreur après l'attente.")
                                return None
                        else:
                            alert.accept()
                            time.sleep(2)
                            src = self.driver.page_source
                    except Exception as alert_error:
                        logger.error(f"Erreur lors de la gestion de l'alerte: {alert_error}")
                        return None
            except Exception as e:
                logger.error(f"Erreur lors du clic sur le lien TVA: {e}")
                return None

        if "Choisir une activité pour déclarer la TVA" in src:
            try:
                radio = self.driver.find_element(By.CSS_SELECTOR, "input[type='radio'][name='idOcfi']")
                radio.click()
            except Exception:
                logger.warning("Sélection d'activité automatique échouée. Tentative alternative...")
                # Attendre un peu et réessayer
                time.sleep(2)
                try:
                    radio = self.driver.find_element(By.CSS_SELECTOR, "input[type='radio'][name='idOcfi']")
                    radio.click()
                    logger.info("Activité sélectionnée avec méthode alternative.")
                except:
                    logger.error("Impossible de sélectionner l'activité automatiquement. Passage au SIREN suivant.")
                    return None

            try:
                valider = self.driver.find_element(By.CSS_SELECTOR, "input[type='image'][name='button.submitValider']")
                valider.click()
            except Exception:
                logger.warning("Bouton Valider introuvable. Tentative alternative...")
                # Attendre un peu et réessayer
                time.sleep(2)
                try:
                    valider = self.driver.find_element(By.CSS_SELECTOR, "input[type='image'][name='button.submitValider']")
                    valider.click()
                    logger.info("Bouton Valider trouvé et cliqué.")
                except:
                    logger.error("Impossible de cliquer sur Valider. Passage au SIREN suivant.")
                    return None

            # Attendre que la nouvelle fenêtre/onglet soit prêt
            # Gérer les alertes JavaScript (notamment l'erreur E02 de surcharge)
            try:
                WebDriverWait(self.driver, 10).until(lambda d: len(d.window_handles) > 1 or "periodes" in d.page_source.lower())
            except UnexpectedAlertPresentException as e:
                # Détecter et gérer l'alerte de surcharge du serveur
                try:
                    alert = self.driver.switch_to.alert
                    alert_text = alert.text
                    logger.warning(f"Alerte détectée: {alert_text}")
                    
                    # Si c'est l'erreur E02 (service surchargé)
                    if "E02" in alert_text or "très sollicité" in alert_text.lower():
                        logger.warning("Service impots.gouv surchargé (E02). Fermeture de l'alerte et attente de 60 secondes...")
                        alert.accept()
                        time.sleep(60)  # Attendre 1 minute avant de continuer
                        # Réessayer une fois après l'attente
                        try:
                            WebDriverWait(self.driver, 10).until(lambda d: len(d.window_handles) > 1 or "periodes" in d.page_source.lower())
                        except (UnexpectedAlertPresentException, TimeoutException):
                            logger.error("Toujours en erreur après l'attente. Passage au SIREN suivant.")
                            return None
                    else:
                        # Autre type d'alerte, on la ferme simplement
                        alert.accept()
                        time.sleep(2)
                except Exception as alert_error:
                    logger.error(f"Erreur lors de la gestion de l'alerte: {alert_error}")
                    return None
            except TimeoutException:
                logger.warning("Timeout lors de l'attente de la navigation TVA")
                return None
            
            time.sleep(1)  # Réduit de 5 à 1 seconde

            try:
                handles = self.driver.window_handles
                if len(handles) > 1:
                    self.driver.switch_to.window(handles[-1])
            except Exception:
                pass

        try:
            es = self.driver.current_window_handle
            return es
        except Exception:
            return None

    def extract_tva_rows_for_current_siren(self, siren: str) -> List[Dict[str, Any]]:
        """
        Extrait table #periodes + (optionnel) PDF si Déposée.
        Retourne uniquement la dernière déclaration à déposer et la dernière déclaration déposée.
        """
        if self.driver is None:
            return []

        dossier_name = self._guess_dossier_name() or siren

        table = WebDriverWait(self.driver, 15).until(EC.presence_of_element_located((By.ID, "periodes")))
        header_map = build_header_index_map(table)

        rows = table.find_elements(By.CSS_SELECTOR, "tbody > tr")
        out: List[Dict[str, Any]] = []

        # Étape 1 : Extraire toutes les déclarations SANS générer de PDF
        # Ne recharger le tableau qu'une seule fois au début
        rows_list = list(rows)  # Convertir en liste pour éviter les rechargements
        for idx, r in enumerate(rows_list):

            try:
                periode_text = r.find_element(By.CSS_SELECTOR, "td.periode").text.strip()
            except Exception:
                continue

            periode_norm = normalize_periode(periode_text) or periode_text

            texte = ""
            texte_cell = None
            try:
                texte_cell = r.find_element(By.CSS_SELECTOR, "td.texte")
                texte = texte_cell.text.strip()
            except Exception:
                pass

            # échéance : priorité à la colonne "date limite de dépôt"
            echeance_txt = get_cell_text_by_header(r, header_map, "date limite", "dépôt")
            if not echeance_txt:
                echeance_txt = get_cell_text_by_header(r, header_map, "date limite", "depot")
            echeance = parse_date(echeance_txt) if echeance_txt else extract_echeance(r.text)

            statut = "Inconnu"
            date_ar = ""

            if texte_cell:
                low = texte.lower()
                if "déclaration déposée" in low or "depos" in low:
                    statut = "Déposée"
                    try:
                        spans = texte_cell.find_elements(By.CSS_SELECTOR, "span.date")
                        if spans:
                            date_ar = parse_date(spans[0].text.strip())
                    except Exception:
                        pass
                elif "déposer" in low or "deposer" in low or "déclarer" in low:
                    statut = "À déposer"
                else:
                    statut = texte or "Inconnu"

            row_out = {
                "siren": siren,
                "dossier": dossier_name,
                "periode": periode_norm,
                "statut": statut,
                "date_ar": date_ar,
                "echeance": echeance,
                "pdf": "",  # Sera rempli après filtrage
                "row_element": r,  # Stocker la référence directe à l'élément plutôt que l'index
            }
            out.append(row_out)
            
            # Stocker le texte brut de la période pour la détermination de la périodicité
            # (important pour détecter "année", "trimestre" dans le texte)
            if periode_text:
                if siren not in self.by_siren_all_periodes:
                    self.by_siren_all_periodes[siren] = []
                if periode_text not in self.by_siren_all_periodes[siren]:
                    self.by_siren_all_periodes[siren].append(periode_text)

        # Étape 2 : Filtrer pour ne garder que la dernière déclaration à déposer et la dernière déclaration déposée
        def periode_to_sort_key(p: str) -> tuple:
            """Convertit une période AAAA-MM en tuple (année, mois) pour tri."""
            if not p or not re.match(r"^\d{4}-\d{2}$", p):
                return (0, 0)
            y, m = p.split("-")
            return (int(y), int(m))

        # Séparer par statut
        deposées = [r for r in out if r.get("statut") == "Déposée"]
        a_deposer = [r for r in out if r.get("statut") == "À déposer"]

        # Trier par période (plus récente en dernier)
        deposées.sort(key=lambda x: periode_to_sort_key(x.get("periode", "")))
        a_deposer.sort(key=lambda x: periode_to_sort_key(x.get("periode", "")))

        # Garder seulement la dernière de chaque catégorie
        filtered_out = []
        if deposées:
            filtered_out.append(deposées[-1])
        if a_deposer:
            filtered_out.append(a_deposer[-1])

        # Étape 3 : Générer le PDF uniquement pour la dernière déclaration déposée
        for row_out in filtered_out:
            if row_out.get("statut") == "Déposée":
                try:
                    # Utiliser la référence directe stockée plutôt que de rechercher
                    r = row_out.get("row_element")
                    periode_cible = row_out.get("periode", "")
                    
                    if r:
                        # Vérifier que l'élément est toujours valide (pas stale)
                        try:
                            r.is_displayed()  # Test si l'élément est toujours valide
                        except Exception:
                            # Si l'élément est stale, le retrouver par période
                            logger.warning(f"Élément stale, recherche par période {periode_cible}")
                            table = self.driver.find_element(By.ID, "periodes")
                            current_rows = table.find_elements(By.CSS_SELECTOR, "tbody > tr")
                            r = None
                            for current_row in current_rows:
                                try:
                                    periode_cell = current_row.find_element(By.CSS_SELECTOR, "td.periode")
                                    periode_text = periode_cell.text.strip()
                                    periode_norm = normalize_periode(periode_text) or periode_text
                                    if periode_norm == periode_cible:
                                        r = current_row
                                        break
                                except Exception:
                                    continue
                        
                        if r:
                            # Utiliser le nouveau processus Playwright pour télécharger le PDF
                            pdf_path = self._download_pdf_via_playwright_sync(dossier_name, periode_cible)
                            row_out["pdf"] = pdf_path
                        else:
                            logger.warning(f"Ligne non trouvée pour la période {periode_cible}")
                    else:
                        logger.warning(f"Aucune référence d'élément pour la période {periode_cible}")
                except Exception as e:
                    logger.warning(f"Impossible de générer le PDF pour {row_out.get('periode')}: {e}")
            
            # Retirer row_element avant d'ajouter aux résultats (ne peut pas être sérialisé)
            row_out.pop("row_element", None)
            self.results.append(row_out)

        # stockage pour fonctions 2 & 3
        self.by_siren_rows[siren] = filtered_out
        return filtered_out

    def _guess_dossier_name(self) -> str:
        """Essaie de deviner le nom du dossier depuis la page."""
        if self.driver is None:
            return ""
        try:
            # Chercher dans le titre ou dans des éléments de la page
            title = self.driver.title
            if title and len(title) > 5:
                return title[:50]
        except Exception:
            pass
        return ""

    async def _download_pdf_via_playwright_declarations(self, dossier_name: str, periode: str) -> Tuple[str, Optional[Dict[str, Any]]]:
        """
        Télécharge le PDF de la dernière déclaration déposée via Playwright
        en utilisant les fonctions Playwright définies dans ce fichier (page Déclarations TVA).
        Retourne (chemin_pdf, données_première_ligne)
        """
        pdf_path = ""
        row_data = None
        
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(
                    headless=False,
                    args=["--disable-blink-features=AutomationControlled", "--disable-dev-shm-usage"],
                )
                
                context = await browser.new_context(
                    viewport={"width": 1280, "height": 720},
                    accept_downloads=True,
                )
                
                try:
                    # Utiliser les fonctions Playwright définies dans ce fichier
                    pro_page = await open_pro_space(context)
                    compte_fiscal_page = await open_compte_fiscal_tab(context, pro_page)
                    declarations_page = await navigate_tva_declarations(compte_fiscal_page)
                    
                    download_dir = Path(PDF_DIR)
                    
                    # Mémoriser les PDFs existants avant le téléchargement
                    existing_pdfs = set(download_dir.glob("*.pdf")) if download_dir.exists() else set()
                    
                    # Appeler download_all qui télécharge le PDF
                    row_data = await download_all(declarations_page, download_dir)
                    
                    # Trouver le PDF téléchargé le plus récent (nouveaux PDFs uniquement)
                    if download_dir.exists():
                        all_pdfs = set(download_dir.glob("*.pdf"))
                        new_pdfs = all_pdfs - existing_pdfs
                        
                        if new_pdfs:
                            # Prendre le PDF le plus récent parmi les nouveaux
                            pdf_files = sorted(new_pdfs, key=lambda p: p.stat().st_mtime, reverse=True)
                            pdf_path = str(pdf_files[0])
                            
                            # Renommer le PDF avec le dossier et la période
                            dossier_safe = make_safe_filename(dossier_name) or "dossier"
                            periode_safe = make_safe_filename(periode) or "periode"
                            new_filename = f"{dossier_safe}_{periode_safe}.pdf"
                            new_path = download_dir / new_filename
                            
                            if new_path.exists() and str(new_path) != pdf_path:
                                new_path.unlink()
                            
                            if str(new_path) != pdf_path:
                                Path(pdf_path).rename(new_path)
                                pdf_path = str(new_path)
                                logger.info(f"PDF renommé : {pdf_path}")
                        else:
                            # Fallback : prendre le PDF le plus récent du dossier
                            pdf_files = sorted(download_dir.glob("*.pdf"), key=lambda p: p.stat().st_mtime, reverse=True)
                            if pdf_files:
                                pdf_path = str(pdf_files[0])
                                logger.info(f"PDF trouvé (fallback) : {pdf_path}")
                        
                finally:
                    await context.close()
                    await browser.close()
        
        except Exception as e:
            logger.error(f"Erreur lors du téléchargement PDF via Playwright: {e}")
            import traceback
            logger.error(traceback.format_exc())
        
        return pdf_path or "", row_data

    def _download_pdf_via_playwright_sync(self, dossier_name: str, periode: str) -> str:
        """
        Wrapper synchrone pour _download_pdf_via_playwright_declarations
        """
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
        
        pdf_path, _ = loop.run_until_complete(
            self._download_pdf_via_playwright_declarations(dossier_name, periode)
        )
        return pdf_path

    def process_siren(self, siren: str) -> None:
        if self.driver is None:
            raise RuntimeError("Driver non initialisé")

        main_handle = self.driver.current_window_handle

        # Sélection dossier
        if not self.select_siren(siren):
            return

        # TVA
        es = self.navigate_to_tva_eservices()
        if not es:
            return

        # Extraction + PDF
        try:
            self.extract_tva_rows_for_current_siren(siren)
        finally:
            # fermer E-Services si onglet séparé
            try:
                handles = self.driver.window_handles
                if len(handles) > 1:
                    cur = self.driver.current_window_handle
                    if cur != main_handle:
                        self.driver.close()
                        self.driver.switch_to.window(main_handle)
            except Exception:
                pass

    def compute_periodicite_and_next_due(self) -> List[Dict[str, str]]:
        """
        Retourne une synthèse par SIREN :
        - periodicite (formaté pour Excel: "TVA trimestrielle" ou "TVA annuelle")
        - prochaine_echeance
        """
        synth: List[Dict[str, str]] = []
        logger.info(f"Calcul périodicité pour {len(self.by_siren_rows)} SIREN(s)")
        
        for siren, rows in self.by_siren_rows.items():
            # Utiliser toutes les périodes extraites (texte brut) pour déterminer la périodicité
            periodes_all_text = self.by_siren_all_periodes.get(siren, [])
            if not periodes_all_text:
                # Fallback : utiliser les périodes normalisées des rows filtrées
                periodes_all_text = [r.get("periode", "") for r in rows]
            
            logger.debug(f"SIREN {siren}: {len(periodes_all_text)} périodes trouvées: {periodes_all_text}")
            
            periodicite = determine_periodicite(periodes_all_text)
            next_due = prochaine_echeance(rows)
            
            synth.append({
                "siren": siren,
                "periodicite": f"TVA {periodicite}" if periodicite != "indeterminee" else "TVA périodicité indéterminée",
                "prochaine_echeance": next_due,
            })
        
        return synth

    def save_excel(self, filename: str = "tva_synthese.xlsx") -> str:
        """Sauvegarde les résultats dans un fichier Excel."""
        out_path = os.path.join(OUTPUT_DIR, filename)
        
        synth = self.compute_periodicite_and_next_due()
        
        with pd.ExcelWriter(out_path, engine='openpyxl') as writer:
            df = pd.DataFrame(self.results)
            if not df.empty:
                df.to_excel(writer, index=False, sheet_name="TVA")
            else:
                # Créer un DataFrame vide avec les colonnes attendues
                df = pd.DataFrame(columns=["siren", "dossier", "periode", "statut", "date_ar", "echeance", "pdf"])
                df.to_excel(writer, index=False, sheet_name="TVA")
            
            # Toujours créer l'onglet Synthese (même s'il est vide)
            if synth.empty:
                synth = pd.DataFrame(columns=["siren", "periodicite", "prochaine_echeance"])
            synth.to_excel(writer, index=False, sheet_name="Synthese")
            
            logger.info(f"Onglet TVA : {len(df)} lignes")
            logger.info(f"Onglet Synthese : {len(synth)} lignes (colonnes: {list(synth.columns)})")

        logger.info(f"Excel enregistré: {out_path}")
        return out_path

    def close(self) -> None:
        if self.driver:
            self.driver.quit()
            logger.info("Navigateur fermé.")


# ============================================================================
# PARTIE 2 : CODE DE impots_tva.py (avec intégration de la recherche SIREN)
# ============================================================================

import json

# Dossiers (impots_tva.py)
SCRIPT_DIR = Path(__file__).parent.absolute()
USER_DATA_DIR = SCRIPT_DIR / "chrome-impots"
DOWNLOADS_BASE = SCRIPT_DIR / "downloads"
DEBUG_DIR = SCRIPT_DIR / "debug"
COOKIES_FILE = SCRIPT_DIR / "impots_cookies.json"

# URLs (impots_tva.py)
IMPOTS_HOME = "https://www.impots.gouv.fr/"
ESpace_PRO_PATTERN = re.compile(r"impots\.gouv\.fr.*espace.*pro|espace.*professionnel", re.I)

# Timeouts (en millisecondes) (impots_tva.py)
TIMEOUT_NAVIGATION = 120000  # 120s
TIMEOUT_ACTION = 60000  # 60s
TIMEOUT_SHORT = 10000  # 10s

# Nombre de tentatives pour les actions critiques (impots_tva.py)
MAX_RETRIES = 3


# ─────────────────────────────────────────
# FONCTIONS UTILITAIRES (impots_tva.py)
# ─────────────────────────────────────────

def ensure_dirs():
    """Crée les dossiers nécessaires s'ils n'existent pas."""
    USER_DATA_DIR.mkdir(exist_ok=True)
    DOWNLOADS_BASE.mkdir(exist_ok=True)
    DEBUG_DIR.mkdir(exist_ok=True)


def get_dated_download_dir() -> Path:
    """Retourne le dossier de téléchargement daté du jour."""
    today = datetime.now().strftime("%Y-%m-%d")
    dir_path = DOWNLOADS_BASE / today
    dir_path.mkdir(exist_ok=True)
    return dir_path


async def safe_screenshot(page: Optional[Page], name: str):
    """Prend une capture d'écran en cas d'erreur."""
    if not page:
        logger.warning("Aucune page disponible pour la capture d'écran")
        return
    try:
        screenshot_path = DEBUG_DIR / f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{name}.png"
        await page.screenshot(path=str(screenshot_path), full_page=True)
        logger.info(f"Screenshot sauvegardé : {screenshot_path}")
    except Exception as e:
        logger.error(f"Erreur lors de la capture d'écran : {e}")


async def retry_action(func, *args, max_retries: int = MAX_RETRIES, **kwargs):
    """Exécute une action avec retry."""
    last_error = None
    for attempt in range(1, max_retries + 1):
        try:
            return await func(*args, **kwargs)
        except Exception as e:
            last_error = e
            logger.warning(f"Tentative {attempt}/{max_retries} échouée : {e}")
            if attempt < max_retries:
                await asyncio.sleep(2)
    raise last_error


# ─────────────────────────────────────────
# FONCTIONS DE NAVIGATION (impots_tva.py)
# ─────────────────────────────────────────

async def open_pro_space(context: BrowserContext) -> Page:
    """
    Ouvre l'espace Professionnel sur impots.gouv.fr.
    Laisse l'utilisateur se connecter si nécessaire.
    """
    logger.info("Ouverture de l'espace Professionnel...")
    
    # Utiliser une page existante ou en créer une nouvelle
    if context.pages:
        page = context.pages[0]
        logger.info("Utilisation de la page existante")
    else:
        page = await context.new_page()
        logger.info("Nouvelle page créée")
    
    try:
        await page.goto(IMPOTS_HOME, wait_until="domcontentloaded", timeout=TIMEOUT_NAVIGATION)
        logger.info(f"Page chargée : {page.url}")
        
        # Cherche le lien vers l'espace Professionnel
        pro_selectors = [
            "a:has-text('Espace Professionnel')",
            "a:has-text('Espace professionnel')",
            "a:has-text('Professionnel')",
            "a[href*='espace-pro']",
            "a[href*='cfspro']",
            "text=/espace.*professionnel/i",
        ]
        
        pro_link = None
        for selector in pro_selectors:
            try:
                pro_link = page.locator(selector).first
                if await pro_link.is_visible(timeout=TIMEOUT_SHORT):
                    break
            except Exception:
                continue
        
        if pro_link:
            logger.info("Clic sur le lien Espace Professionnel...")
            await pro_link.click(timeout=TIMEOUT_ACTION)
            await page.wait_for_load_state("domcontentloaded", timeout=TIMEOUT_NAVIGATION)
            logger.info(f"Navigation vers : {page.url}")
        else:
            logger.warning("Lien Espace Professionnel non trouvé automatiquement.")
            logger.info("Veuillez naviguer manuellement vers l'espace PRO si nécessaire.")
        
        # Attendre que l'utilisateur soit connecté (détection de la présence d'un lien "Compte fiscal" ou équivalent)
        logger.info("Attente de la connexion (ou vérification si déjà connecté)...")
        await asyncio.sleep(5)  # Délai pour permettre la connexion
        
        # Vérifie si on est sur une page d'authentification
        login_indicators = [
            "input[type='password']",
            "input[name*='password']",
            "input[name*='motdepasse']",
            "text=/identifiant|connexion|se connecter/i",
        ]
        
        is_login_page = False
        for indicator in login_indicators:
            try:
                elem = page.locator(indicator).first
                if await elem.is_visible(timeout=TIMEOUT_SHORT):
                    is_login_page = True
                    break
            except Exception:
                continue
        
        if is_login_page:
            logger.info("=" * 60)
            logger.info("⚠️  PAGE DE CONNEXION DÉTECTÉE")
            logger.info("=" * 60)
            logger.info("Veuillez vous connecter manuellement dans le navigateur.")
            logger.info("Le script attendra 60 secondes, puis continuera automatiquement.")
            logger.info("=" * 60)
            # Attendre que l'utilisateur se connecte (60 secondes)
            await asyncio.sleep(60)
            logger.info("Poursuite de l'automatisation...")
        
        return page
        
    except Exception as e:
        await safe_screenshot(page, "error_open_pro_space")
        logger.error(f"Erreur lors de l'ouverture de l'espace PRO : {e}")
        raise


async def select_siren_playwright(page: Page, siren: str) -> bool:
    """
    Sélectionne un SIREN avec Playwright (similaire à select_siren de tva_full_automation_fonctions.py).
    """
    logger.info(f"Sélection du SIREN {siren}...")
    
    siren_digits = re.sub(r"\D+", "", siren or "")
    if len(siren_digits) != 9:
        logger.warning(f"SIREN invalide (9 chiffres requis) : {siren}")
        return False
    
    try:
        # Aller sur la page de sélection SIREN
        await page.goto(SIREN_PAGE_URL, wait_until="domcontentloaded", timeout=TIMEOUT_NAVIGATION)
        await asyncio.sleep(0.5)
        
        # Chercher le champ SIREN
        champ_siren = None
        siren_selectors = [
            "input[name*='siren' i]",
            "input[id*='siren' i]",
            "input[placeholder*='siren' i]",
            "input[placeholder*='siret' i]",
            "input[aria-label*='siren' i]",
            "input[type='text']",
        ]
        
        for selector in siren_selectors:
            try:
                champ_siren = page.locator(selector).first
                if await champ_siren.is_visible(timeout=TIMEOUT_SHORT):
                    logger.info(f"Champ SIREN trouvé avec : {selector}")
                    break
            except Exception:
                continue
        
        if not champ_siren:
            logger.error("Champ SIREN introuvable")
            await safe_screenshot(page, f"siren_field_not_found_{siren}")
            return False
        
        # Remplir le champ SIREN
        await champ_siren.clear()
        await champ_siren.type(siren_digits, delay=100)
        logger.info(f"Champ SIREN renseigné avec {siren_digits}")
        await asyncio.sleep(0.5)
        
        # Chercher le bouton de validation
        valider_selectors = [
            "input[type='submit']",
            "input[type='image'][name*='valider' i]",
            "button:has-text('Valider')",
            "button:has-text('Rechercher')",
            "input[value*='Valider' i]",
            "input[value*='Rechercher' i]",
        ]
        
        bouton_valider = None
        for selector in valider_selectors:
            try:
                bouton_valider = page.locator(selector).first
                if await bouton_valider.is_visible(timeout=TIMEOUT_SHORT):
                    logger.info(f"Bouton de validation trouvé avec : {selector}")
                    break
            except Exception:
                continue
        
        if not bouton_valider:
            logger.error("Bouton de validation introuvable")
            await safe_screenshot(page, f"validate_button_not_found_{siren}")
            return False
        
        # Cliquer sur le bouton
        await bouton_valider.click(timeout=TIMEOUT_ACTION)
        await page.wait_for_load_state("domcontentloaded", timeout=TIMEOUT_NAVIGATION)
        await asyncio.sleep(1)
        
        logger.info(f"SIREN {siren} sélectionné avec succès")
        return True
        
    except Exception as e:
        logger.error(f"Erreur lors de la sélection du SIREN {siren}: {e}")
        await safe_screenshot(page, f"error_select_siren_{siren}")
        return False


async def navigate_to_tva_eservices_playwright(context: BrowserContext, page: Page) -> Tuple[Page, Optional[Dict[str, Any]]]:
    """
    Navigue vers la page TVA E-Services et récupère la date d'exigibilité depuis le tableau #periodes.
    Reprend la logique de navigate_to_tva_eservices de tva_full_automation_fonctions.py mais avec Playwright.
    Retourne (page_tva, données_extractées) - la page peut être un nouvel onglet
    """
    logger.info("Navigation vers TVA E-Services...")
    
    # Attendre que la page soit chargée
    await page.wait_for_load_state("domcontentloaded", timeout=TIMEOUT_NAVIGATION)
    await asyncio.sleep(0.5)
    
    # Vérifier si on est déjà sur la page TVA ou si on doit cliquer sur TVA
    page_content = await page.content()
    
    if "Choisir une activité pour déclarer la TVA" not in page_content:
        # Chercher le lien TVA
        tva_selectors = [
            "text=/TVA/i",
            "a:has-text('TVA')",
            "a[href*='tva']",
            "a[href*='TVA']",
        ]
        
        tva_link = None
        for selector in tva_selectors:
            try:
                tva_link = page.locator(selector).first
                if await tva_link.is_visible(timeout=TIMEOUT_SHORT):
                    logger.info(f"Lien TVA trouvé avec : {selector}")
                    break
            except Exception as e:
                logger.debug(f"Sélecteur TVA '{selector}' échoué : {e}")
                continue
        
        if not tva_link:
            logger.warning("Lien TVA non trouvé automatiquement")
        else:
            # Vérifier si le lien ouvre un nouvel onglet
            target_attr = await tva_link.get_attribute("target")
            logger.info(f"Attribut target du lien TVA : {target_attr}")
            
            # Cliquer sur le lien TVA en gérant l'ouverture d'un nouvel onglet
            if target_attr in ["_blank", "EServices"]:
                # Le lien ouvre un nouvel onglet
                try:
                    async with context.expect_page(timeout=TIMEOUT_NAVIGATION) as new_page_info:
                        await tva_link.click(timeout=TIMEOUT_ACTION)
                    new_page = await new_page_info.value
                    await new_page.wait_for_load_state("domcontentloaded", timeout=TIMEOUT_NAVIGATION)
                    await asyncio.sleep(0.5)
                    page = new_page  # Utiliser le nouvel onglet
                    logger.info(f"Nouvel onglet TVA ouvert : {page.url}")
                except Exception as e:
                    logger.warning(f"Erreur lors de l'ouverture du nouvel onglet TVA: {e}")
                    # Fallback : clic normal
                    await tva_link.click(timeout=TIMEOUT_ACTION)
                    await page.wait_for_load_state("domcontentloaded", timeout=TIMEOUT_NAVIGATION)
                    await asyncio.sleep(0.5)
            else:
                # Navigation dans le même onglet
                await tva_link.click(timeout=TIMEOUT_ACTION)
                await page.wait_for_load_state("domcontentloaded", timeout=TIMEOUT_NAVIGATION)
                await asyncio.sleep(0.5)
    
    # Vérifier à nouveau le contenu de la page
    await asyncio.sleep(0.5)
    page_content = await page.content()
    
    # Si on est sur une page de choix d'activité, sélectionner la première
    if "Choisir une activité pour déclarer la TVA" in page_content:
        try:
            # Sélectionner le radio button
            radio = page.locator("input[type='radio'][name='idOcfi']").first
            if await radio.is_visible(timeout=TIMEOUT_SHORT):
                await radio.click(timeout=TIMEOUT_ACTION)
                await asyncio.sleep(0.2)
                
                # Cliquer sur le bouton Valider
                valider = page.locator("input[type='image'][name='button.submitValider']").first
                if await valider.is_visible(timeout=TIMEOUT_SHORT):
                    # Attendre qu'un nouvel onglet s'ouvre éventuellement
                    try:
                        async with context.expect_page(timeout=TIMEOUT_ACTION) as new_page_info:
                            await valider.click(timeout=TIMEOUT_ACTION)
                        new_page = await new_page_info.value
                        await new_page.wait_for_load_state("domcontentloaded", timeout=TIMEOUT_NAVIGATION)
                        await asyncio.sleep(1)
                        page = new_page  # Utiliser le nouvel onglet
                        logger.info("Nouvel onglet TVA E-Services ouvert")
                    except Exception:
                        # Pas de nouvel onglet, navigation dans le même onglet
                        await valider.click(timeout=TIMEOUT_ACTION)
                        await page.wait_for_load_state("domcontentloaded", timeout=TIMEOUT_NAVIGATION)
                        await asyncio.sleep(1)
        except Exception as e:
            logger.warning(f"Erreur lors de la sélection d'activité: {e}")
    
    # Attendre le tableau #periodes
    try:
        table = page.locator("#periodes").first
        await table.wait_for(state="attached", timeout=TIMEOUT_ACTION)
        await asyncio.sleep(0.5)
        
        if not await table.is_visible(timeout=TIMEOUT_SHORT):
            logger.warning("Tableau #periodes présent mais non visible, attente supplémentaire...")
            await asyncio.sleep(2)
    except Exception as e:
        logger.error(f"Tableau #periodes introuvable: {e}")
        await safe_screenshot(page, "periodes_not_found")
        return page, None
    
    # Extraire les données du tableau #periodes
    result = {}
    
    try:
        # Extraire les en-têtes
        headers = []
        header_elements = table.locator("thead th, thead td")
        header_count = await header_elements.count()
        for i in range(header_count):
            try:
                header = header_elements.nth(i)
                text = await header.inner_text()
                headers.append(text.strip() if text else f"Colonne_{i+1}")
            except Exception:
                headers.append(f"Colonne_{i+1}")
        
        # Extraire la première ligne (dernière déclaration)
        rows = table.locator("tbody tr")
        row_count = await rows.count()
        
        if row_count > 0:
            first_row = rows.first
            cells = first_row.locator("td")
            cell_count = await cells.count()
            
            # Extraire les données
            for col_idx in range(min(cell_count, len(headers) if headers else cell_count)):
                try:
                    cell = cells.nth(col_idx)
                    text = await cell.inner_text()
                    col_name = headers[col_idx] if col_idx < len(headers) else f"Colonne_{col_idx+1}"
                    result[col_name] = text.strip() if text else ""
                except Exception:
                    result[headers[col_idx] if col_idx < len(headers) else f"Colonne_{col_idx+1}"] = ""
            
            # Chercher spécifiquement la date d'exigibilité (échéance)
            echeance = ""
            for key, value in result.items():
                if "échéance" in key.lower() or "echeance" in key.lower() or "limite" in key.lower() or "dépôt" in key.lower():
                    echeance = parse_date(value) if value else ""
                    break
            
            result["date_exigibilite"] = echeance
            
            # Extraire la période
            periode_text = result.get("Période", result.get("periode", ""))
            result["periode"] = normalize_periode(periode_text) or periode_text
            
            # Extraire le statut
            texte_cell_text = ""
            try:
                texte_cell = first_row.locator("td.texte").first
                if await texte_cell.count() > 0:
                    texte_cell_text = await texte_cell.inner_text()
                    texte_cell_text = texte_cell_text.strip().lower()
            except Exception:
                pass
            
            if "déposée" in texte_cell_text or "depos" in texte_cell_text:
                result["statut"] = "Déposée"
            elif "déposer" in texte_cell_text or "deposer" in texte_cell_text:
                result["statut"] = "À déposer"
            else:
                result["statut"] = "Inconnu"
    
    except Exception as e:
        logger.error(f"Erreur lors de l'extraction des données TVA: {e}")
        await safe_screenshot(page, "error_extract_tva")
    
    return page, result


async def open_compte_fiscal_tab(context: BrowserContext, current_page: Page) -> Page:
    """
    Clique sur "Compte fiscal" qui ouvre un nouvel onglet.
    Retourne la page du nouvel onglet.
    """
    logger.info("Recherche du lien 'Compte fiscal'...")
    
    # Attendre que la page soit complètement chargée
    await current_page.wait_for_load_state("networkidle", timeout=TIMEOUT_NAVIGATION)
    await asyncio.sleep(2)  # Délai supplémentaire pour le chargement des éléments JS
    
    # Sélecteurs pour "Compte fiscal" (plus exhaustifs)
    compte_fiscal_selectors = [
        "a:has-text('Compte fiscal')",
        "button:has-text('Compte fiscal')",
        "text=/compte fiscal/i",
        "a[title*='Compte fiscal']",
        "a[title*='compte fiscal']",
        "button[title*='Compte fiscal']",
        "a[href*='compte']",
        "a[href*='Compte']",
        "//a[contains(text(), 'Compte fiscal')]",
        "//button[contains(text(), 'Compte fiscal')]",
        "//*[contains(text(), 'Compte fiscal')]//ancestor::a[1]",
        "//*[contains(text(), 'Compte fiscal')]//ancestor::button[1]",
    ]
    
    compte_fiscal_link = None
    working_selector = None
    for selector in compte_fiscal_selectors:
        try:
            if selector.startswith("//"):
                # XPath
                compte_fiscal_link = current_page.locator(selector).first
            else:
                # CSS selector
                compte_fiscal_link = current_page.locator(selector).first
            
            # Vérifier si l'élément existe et est visible
            count = await compte_fiscal_link.count()
            if count > 0:
                is_visible = await compte_fiscal_link.is_visible(timeout=TIMEOUT_SHORT)
                if is_visible:
                    logger.info(f"Lien 'Compte fiscal' trouvé avec le sélecteur : {selector}")
                    working_selector = selector
                    break
        except Exception as e:
            logger.debug(f"Sélecteur '{selector}' échoué : {e}")
            continue
    
    if not compte_fiscal_link or not working_selector:
        await safe_screenshot(current_page, "compte_fiscal_not_found")
        logger.error(f"URL actuelle : {current_page.url}")
        logger.error("Lien 'Compte fiscal' introuvable. Capture d'écran sauvegardée.")
        raise Exception("Lien 'Compte fiscal' introuvable sur la page. Vérifiez la capture d'écran dans le dossier debug/")
    
    # Recréer le locator avec le sélecteur qui a fonctionné pour éviter les problèmes de stale element
    if working_selector.startswith("//"):
        compte_fiscal_link = current_page.locator(working_selector).first
    else:
        compte_fiscal_link = current_page.locator(working_selector).first
    
    # Vérifier la visibilité
    try:
        is_visible = await compte_fiscal_link.is_visible(timeout=TIMEOUT_SHORT)
        if not is_visible:
            logger.warning("Lien 'Compte fiscal' trouvé mais non visible, tentative de scroll...")
            await compte_fiscal_link.scroll_into_view_if_needed()
            await asyncio.sleep(1)
    except Exception:
        pass
    
    # Vérifier si le lien ouvre un nouvel onglet
    try:
        target_attr = await compte_fiscal_link.get_attribute("target", timeout=TIMEOUT_SHORT)
    except Exception as e:
        logger.warning(f"Impossible d'obtenir l'attribut target, utilisation par défaut : {e}")
        target_attr = None
    
    logger.info(f"Attribut target du lien : {target_attr}")
    
    logger.info("Clic sur 'Compte fiscal'...")
    
    # Si target="_blank" ou target="EServices", attendre un nouvel onglet
    if target_attr in ["_blank", "EServices"]:
        async with context.expect_page(timeout=TIMEOUT_NAVIGATION) as new_page_info:
            await compte_fiscal_link.click(timeout=TIMEOUT_ACTION)
        new_page = await new_page_info.value
        await new_page.wait_for_load_state("domcontentloaded", timeout=TIMEOUT_NAVIGATION)
        logger.info(f"Nouvel onglet ouvert : {new_page.url}")
        return new_page
    else:
        # Navigation dans le même onglet
        await compte_fiscal_link.click(timeout=TIMEOUT_ACTION)
        await current_page.wait_for_load_state("networkidle", timeout=TIMEOUT_NAVIGATION)
        logger.info(f"Navigation dans le même onglet : {current_page.url}")
        return current_page


async def navigate_tva_declarations(page: Page) -> Optional[Page]:
    """
    Navigue via le menu déroulant :
    "ACCÈS PAR IMPÔT" (hover) → "Taxe sur la valeur ajoutée et taxes assimilées" → "Déclarations"
    """
    logger.info("Navigation vers TVA > Déclarations...")
    
    # Étape 1 : Trouver et survoler "ACCÈS PAR IMPÔT"
    access_impot_selectors = [
        "text=/accès par impôt/i",
        "text=/ACCÈS PAR IMPÔT/i",
        "a:has-text('ACCÈS PAR IMPÔT')",
        "li:has-text('ACCÈS PAR IMPÔT')",
        "[role='menuitem']:has-text('ACCÈS PAR IMPÔT')",
    ]
    
    access_impot_menu = None
    for selector in access_impot_selectors:
        try:
            access_impot_menu = page.locator(selector).first
            if await access_impot_menu.is_visible(timeout=TIMEOUT_SHORT):
                logger.info(f"Menu 'ACCÈS PAR IMPÔT' trouvé avec : {selector}")
                break
        except Exception:
            continue
    
    if not access_impot_menu:
        await safe_screenshot(page, "access_impot_not_found")
        raise Exception("Menu 'ACCÈS PAR IMPÔT' introuvable")
    
    # Hover robuste avec plusieurs méthodes
    logger.info("Survol du menu 'ACCÈS PAR IMPÔT'...")
    try:
        await access_impot_menu.hover(timeout=TIMEOUT_ACTION)
        await asyncio.sleep(0.5)  # Délai pour l'animation
        
        # Tentative supplémentaire avec dispatch_event si nécessaire
        await access_impot_menu.dispatch_event("mouseover")
        await access_impot_menu.dispatch_event("mouseenter")
        await asyncio.sleep(0.5)
        
    except Exception as e:
        logger.warning(f"Erreur lors du hover, tentative avec dispatch_event : {e}")
        await access_impot_menu.dispatch_event("mouseover")
        await asyncio.sleep(1)
    
    # Étape 2 : Attendre que le sous-menu soit visible, puis cliquer sur "Taxe sur la valeur ajoutée"
    tva_menu_selectors = [
        "text=/taxe sur la valeur ajoutée/i",
        "text=/TVA.*taxes assimilées/i",
        "a:has-text('Taxe sur la valeur ajoutée')",
        "text=/TVA/i",
    ]
    
    tva_menu = None
    for selector in tva_menu_selectors:
        try:
            tva_menu = page.locator(selector).first
            # Attendre que le sous-menu soit visible
            await tva_menu.wait_for(state="visible", timeout=TIMEOUT_ACTION)
            logger.info(f"Menu TVA trouvé avec : {selector}")
            break
        except Exception:
            continue
    
    if not tva_menu:
        await safe_screenshot(page, "tva_menu_not_found")
        # Réessayer le hover
        await access_impot_menu.hover(timeout=TIMEOUT_ACTION)
        await asyncio.sleep(1)
        
        # Nouvelle tentative
        for selector in tva_menu_selectors:
            try:
                tva_menu = page.locator(selector).first
                if await tva_menu.is_visible(timeout=TIMEOUT_SHORT):
                    break
            except Exception:
                continue
    
    if not tva_menu:
        raise Exception("Menu TVA introuvable après hover")
    
    # Hover sur le menu TVA pour afficher le sous-menu "Déclarations"
    logger.info("Survol du menu TVA...")
    await tva_menu.hover(timeout=TIMEOUT_ACTION)
    await asyncio.sleep(0.5)
    
    # Vérifier si on est déjà sur la mauvaise page (Liste des références)
    try:
        page_content = await page.content()
        if "Liste des références des obligations fiscales" in page_content or "secteur d'activité" in page_content.lower():
            logger.warning("Page 'Liste des références des obligations fiscales et secteur d'activité' détectée - passage au SIREN suivant")
            await safe_screenshot(page, "wrong_page_references_obligations")
            return None
    except Exception:
        pass  # Continuer même si la vérification échoue
    
    # Étape 3 : Cliquer sur "Déclarations"
    declarations_selectors = [
        "text=/déclarations/i",
        "a:has-text('Déclarations')",
        "text=/Déclarations/i",
    ]
    
    declarations_link = None
    for selector in declarations_selectors:
        try:
            declarations_link = page.locator(selector).first
            await declarations_link.wait_for(state="visible", timeout=TIMEOUT_ACTION)
            logger.info(f"Lien 'Déclarations' trouvé avec : {selector}")
            break
        except Exception:
            continue
    
    if not declarations_link:
        await safe_screenshot(page, "declarations_not_found")
        logger.warning("Lien 'Déclarations' introuvable - passage au SIREN suivant")
        return None
    
    logger.info("Clic sur 'Déclarations'...")
    await declarations_link.click(timeout=TIMEOUT_ACTION)
    await page.wait_for_load_state("networkidle", timeout=TIMEOUT_NAVIGATION)
    
    # Vérifier à nouveau après le clic si on est sur la bonne page
    try:
        await asyncio.sleep(1)  # Délai pour le chargement
        page_content = await page.content()
        if "Liste des références des obligations fiscales" in page_content or "secteur d'activité" in page_content.lower():
            logger.warning("Page 'Liste des références des obligations fiscales et secteur d'activité' détectée après clic - passage au SIREN suivant")
            await safe_screenshot(page, "wrong_page_references_obligations_after_click")
            return None
    except Exception:
        pass  # Continuer même si la vérification échoue
    
    logger.info(f"Page Déclarations TVA chargée : {page.url}")
    
    return page


async def download_all(page: Page, download_dir: Path) -> Optional[Dict[str, Any]]:
    """
    Télécharge uniquement la dernière déclaration déposée (première ligne du tableau).
    Retourne les informations de la première ligne sous forme de dictionnaire.
    """
    logger.info("Recherche de la dernière déclaration déposée (première ligne)...")
    
    # Attendre que le tableau soit chargé
    await page.wait_for_load_state("networkidle", timeout=TIMEOUT_NAVIGATION)
    await asyncio.sleep(2)  # Délai pour le chargement JS
    
    downloaded_count = 0
    row_data = None
    
    try:
        # Extraire les en-têtes de colonnes
        headers = []
        header_selectors = [
            "//table[contains(@class, 'ui-datatable')]//thead//th",
            "table.ui-datatable thead th",
            "table thead th",
        ]
        for selector in header_selectors:
            try:
                header_elements = page.locator(selector)
                header_count = await header_elements.count()
                for i in range(header_count):
                    try:
                        header = header_elements.nth(i)
                        text = await header.inner_text()
                        headers.append(text.strip() if text else f"Colonne_{i+1}")
                    except Exception:
                        headers.append(f"Colonne_{i+1}")
                if headers:
                    break
            except Exception:
                continue
        
        # Trouver le tableau
        rows = page.locator("table.ui-datatable tbody tr, table tbody tr")
        row_count = await rows.count()
        logger.info(f"  {row_count} ligne(s) trouvée(s) dans le tableau")
        
        if row_count == 0:
            logger.warning("Aucune ligne trouvée dans le tableau")
            await safe_screenshot(page, "no_rows_found")
            return None
        
        # Ne traiter QUE la première ligne (dernière déclaration déposée)
        row_idx = 0
        row = rows.nth(row_idx)
        cells = row.locator("td")
        cell_count = await cells.count()
        
        # Extraire les données de la première ligne
        row_data = {}
        for col_idx in range(min(cell_count, len(headers) if headers else cell_count)):
            try:
                cell = cells.nth(col_idx)
                cell_text = await cell.inner_text()
                col_name = headers[col_idx] if col_idx < len(headers) else f"Colonne_{col_idx+1}"
                row_data[col_name] = cell_text.strip() if cell_text else ""
            except Exception:
                col_name = headers[col_idx] if col_idx < len(headers) else f"Colonne_{col_idx+1}"
                row_data[col_name] = ""
        
        logger.info(f"  Données extraites de la première ligne : {len(row_data)} colonne(s)")
        for key, value in row_data.items():
            logger.info(f"    {key}: {value[:50]}")  # Limiter l'affichage à 50 caractères
        
        if cell_count >= 11:
            # Prendre la colonne 11 (index 10)
            col11 = cells.nth(10)
            
            # Chercher tous les liens dans cette colonne
            links = col11.locator("a")
            link_count = await links.count()
            
            logger.info(f"  Première ligne : {link_count} lien(s) trouvé(s) dans la colonne 11")
            
            if link_count > 0:
                for link_idx in range(link_count):
                    try:
                        link = links.nth(link_idx)
                        if await link.is_visible(timeout=TIMEOUT_SHORT):
                            downloaded_count += 1
                            
                            logger.info(f"  → Téléchargement du PDF {downloaded_count} (ligne {row_idx + 1}, élément {link_idx + 1}/{link_count})...")
                            
                            await link.scroll_into_view_if_needed()
                            await asyncio.sleep(0.3)
                            
                            # Télécharger
                            download_success = False
                            download = None
                            
                            try:
                                async with page.expect_download(timeout=TIMEOUT_ACTION) as download_info:
                                    await link.click(timeout=TIMEOUT_ACTION)
                                download = await download_info.value
                                download_success = True
                            except PlaywrightTimeoutError:
                                try:
                                    async with page.expect_download(timeout=TIMEOUT_ACTION) as download_info:
                                        await link.click(force=True, timeout=TIMEOUT_ACTION)
                                    download = await download_info.value
                                    download_success = True
                                except Exception:
                                    pass
                            
                            if download_success and download:
                                suggested_filename = download.suggested_filename or f"declaration_ligne1_e{link_idx+1}.pdf"
                                final_filename = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{downloaded_count:03d}_ligne1_{suggested_filename}"
                                final_path = download_dir / final_filename
                                await download.save_as(final_path)
                                logger.info(f"  ✓✓✓ PDF sauvegardé : {final_path}")
                                await asyncio.sleep(1.5)
                            else:
                                logger.warning(f"  ✗ Échec téléchargement élément {link_idx + 1}")
                                downloaded_count -= 1
                    except Exception as e:
                        logger.debug(f"    Erreur lien {link_idx}: {e}")
                        continue
            else:
                logger.warning("  Aucun lien trouvé dans la colonne 11 de la première ligne")
        else:
            logger.warning(f"  La première ligne n'a pas assez de colonnes (trouvé: {cell_count}, attendu: >= 11)")
        
        if downloaded_count > 0:
            logger.info(f"✓ Téléchargement terminé : {downloaded_count} fichier(s) téléchargé(s)")
        else:
            logger.warning("✗ Aucun PDF téléchargé")
            await safe_screenshot(page, "no_pdf_downloaded")
        
        return row_data
    
    except Exception as e:
        logger.error(f"Erreur lors du téléchargement : {e}")
        import traceback
        logger.error(traceback.format_exc())
        await safe_screenshot(page, "error_download")
        return row_data


# ─────────────────────────────────────────
# FONCTION PRINCIPALE COMBINÉE
# ─────────────────────────────────────────

async def main_playwright(html_file_path: Optional[str] = None):
    """
    Fonction principale Playwright avec intégration de la recherche SIREN.
    Traite chaque SIREN de la liste SIRENS.
    
    Args:
        html_file_path: Chemin optionnel vers le fichier HTML à mettre à jour avec les résultats
    """
    ensure_dirs()
    download_dir = get_dated_download_dir()
    logger.info(f"Dossier de téléchargement : {download_dir}")
    if html_file_path:
        logger.info(f"Fichier HTML fourni pour mise à jour : {html_file_path}")
    else:
        logger.info("Aucun fichier HTML fourni pour mise à jour")
    
    async with async_playwright() as p:
        logger.info("Lancement de Chrome...")
        logger.info(f"Dossier téléchargements : {download_dir}")
        
        browser = await p.chromium.launch(
            headless=False,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
            ],
        )
        logger.info("✓ Navigateur lancé")
        
        context = await browser.new_context(
            viewport={"width": 1280, "height": 720},
            accept_downloads=True,
        )
        logger.info("✓ Contexte créé")
        
        # Charger les cookies s'ils existent
        if COOKIES_FILE.exists():
            try:
                with open(COOKIES_FILE, 'r', encoding='utf-8') as f:
                    cookies = json.load(f)
                await context.add_cookies(cookies)
                logger.info(f"✓ {len(cookies)} cookie(s) chargé(s)")
            except Exception as e:
                logger.warning(f"Impossible de charger les cookies : {e}")
        
        try:
            # Étape 1 : Ouvrir l'espace Professionnel
            pro_page = await open_pro_space(context)
            
            # Traiter chaque SIREN
            all_results = []
            for idx, siren in enumerate(SIRENS, 1):
                logger.info("=" * 60)
                logger.info(f"Traitement du SIREN {idx}/{len(SIRENS)}: {siren}")
                logger.info("=" * 60)
                
                try:
                    # Étape 1 : Sélectionner le SIREN
                    if not await select_siren_playwright(pro_page, siren):
                        logger.warning(f"Impossible de sélectionner le SIREN {siren}, passage au suivant")
                        continue
                    
                    # Étape 2 : Aller dans le compte fiscal (depuis la page du dossier)
                    compte_fiscal_page = await open_compte_fiscal_tab(context, pro_page)
                    
                    # Étape 3 : Naviguer vers TVA > Déclarations
                    declarations_page = await navigate_tva_declarations(compte_fiscal_page)
                    
                    if declarations_page is None:
                        logger.warning(f"Impossible de naviguer vers Déclarations pour le SIREN {siren}, passage au suivant")
                        # Fermer l'onglet compte fiscal si c'était un nouvel onglet
                        if compte_fiscal_page != pro_page:
                            await compte_fiscal_page.close()
                        continue
                    
                    # Étape 4 : Télécharger le PDF et récupérer les infos du tableau
                    row_data = await download_all(declarations_page, download_dir)
                    
                    if row_data:
                        row_data["siren"] = siren
                        all_results.append(row_data)
                        logger.info(f"✓ SIREN {siren} traité avec succès")
                    else:
                        logger.warning(f"✗ Aucune donnée extraite pour le SIREN {siren}")
                    
                    # Fermer les onglets ouverts si nécessaire
                    # Fermer l'onglet declarations si c'était un nouvel onglet
                    if declarations_page and declarations_page != pro_page and declarations_page != compte_fiscal_page:
                        try:
                            await declarations_page.close()
                        except Exception:
                            pass
                    
                    # Fermer l'onglet compte fiscal si c'était un nouvel onglet
                    if compte_fiscal_page != pro_page:
                        try:
                            await compte_fiscal_page.close()
                        except Exception:
                            pass
                    
                    # Retourner à la page principale pour le SIREN suivant
                    # S'assurer qu'on utilise bien pro_page et qu'elle est toujours ouverte
                    try:
                        if pro_page.is_closed():
                            # Si pro_page a été fermée, récupérer la première page du contexte
                            if context.pages:
                                pro_page = context.pages[0]
                                logger.info("Utilisation de la première page du contexte")
                            else:
                                # Créer une nouvelle page si nécessaire
                                logger.warning("Aucune page disponible, création d'une nouvelle page")
                                pro_page = await context.new_page()
                                await open_pro_space(context)
                        else:
                            # Revenir à la page principale en naviguant vers la page SIREN
                            await pro_page.goto(SIREN_PAGE_URL, wait_until="domcontentloaded", timeout=TIMEOUT_NAVIGATION)
                            await asyncio.sleep(1)
                            logger.info("Retour à la page de sélection SIREN")
                    except Exception as e:
                        logger.warning(f"Impossible de revenir à la page SIREN : {e}")
                        # Essayer de récupérer une page existante
                        if context.pages:
                            pro_page = context.pages[0]
                    
                except Exception as e:
                    logger.error(f"Erreur lors du traitement du SIREN {siren}: {e}")
                    import traceback
                    logger.error(traceback.format_exc())
                    
                    # En cas d'erreur, essayer de revenir à la page principale
                    try:
                        if not pro_page.is_closed():
                            await pro_page.goto(SIREN_PAGE_URL, wait_until="domcontentloaded", timeout=TIMEOUT_NAVIGATION)
                    except Exception:
                        pass
                    
                    continue
            
            # Sauvegarder les résultats
            if all_results:
                try:
                    import pandas as pd
                    df = pd.DataFrame(all_results)
                    excel_path = download_dir / f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_resultats_tva.xlsx"
                    df.to_excel(excel_path, index=False, engine='openpyxl')
                    logger.info(f"✓ Résultats sauvegardés (Excel) : {excel_path}")
                except Exception as e:
                    logger.error(f"Erreur lors de la sauvegarde Excel : {e}")
                
                # Mettre à jour le fichier HTML si fourni
                if html_file_path:
                    logger.info(f"Chemin du fichier HTML fourni : {html_file_path}")
                    if Path(html_file_path).exists():
                        logger.info(f"Le fichier HTML existe, mise à jour avec {len(all_results)} résultat(s)...")
                        try:
                            update_html_with_results(html_file_path, all_results)
                        except Exception as e:
                            logger.error(f"Erreur lors de la mise à jour du fichier HTML : {e}")
                            import traceback
                            logger.error(traceback.format_exc())
                    else:
                        logger.warning(f"Le fichier HTML n'existe pas : {html_file_path}")
                else:
                    logger.warning("Aucun fichier HTML fourni, les résultats ne seront pas ajoutés au HTML")
            
            logger.info("✓ Automatisation terminée avec succès !")
            logger.info(f"Fichiers téléchargés dans : {download_dir}")
            
            # Sauvegarder les cookies pour la prochaine fois
            try:
                cookies = await context.cookies()
                if cookies:
                    with open(COOKIES_FILE, 'w', encoding='utf-8') as f:
                        json.dump(cookies, f, indent=2, ensure_ascii=False)
                    logger.info(f"✓ {len(cookies)} cookie(s) sauvegardé(s)")
            except Exception as e:
                logger.warning(f"Impossible de sauvegarder les cookies : {e}")
            
        except Exception as e:
            logger.error(f"Erreur fatale : {e}")
            import traceback
            logger.error(traceback.format_exc())
            await safe_screenshot(context.pages[-1] if context.pages else None, "error_main")
            raise
        finally:
            try:
                await context.close()
                await browser.close()
                logger.info("Navigateur fermé")
            except Exception as e:
                logger.warning(f"Erreur lors de la fermeture : {e}")


# ─────────────────────────────────────────
# MAIN PRINCIPAL
# ─────────────────────────────────────────

if __name__ == "__main__":
    import sys
    import argparse
    
    # Parser les arguments de la ligne de commande
    parser = argparse.ArgumentParser(description='Export TVA multi-dossiers (Selenium + Playwright)')
    parser.add_argument('--sirens-file', type=str, help='Fichier JSON contenant la liste des SIREN')
    parser.add_argument('--html-file', type=str, help='Fichier HTML contenant un tableau de clients (colonne SIREN/SIRET)')
    parser.add_argument('--mode', type=str, choices=['selenium', 'playwright'], default='playwright',
                        help='Mode d\'exécution: playwright (impots_tva.py) ou selenium (tva_full_automation_fonctions.py). Par défaut: playwright')
    args = parser.parse_args()
    
    # Charger les SIREN : priorité au fichier JSON (sirens_file) sur le fichier HTML
    if args.sirens_file:
        SIRENS = load_sirens_from_file(args.sirens_file)
        print(f"[INFO] {len(SIRENS)} SIREN(s) chargé(s) depuis {args.sirens_file}")
        logger.info(f"{len(SIRENS)} SIREN(s) chargé(s) depuis {args.sirens_file}")
    # Sinon, charger depuis le fichier HTML si fourni
    elif args.html_file:
        SIRENS = load_sirens_from_html(args.html_file)
        print(f"[INFO] {len(SIRENS)} SIREN(s) chargé(s) depuis {args.html_file}")
        logger.info(f"{len(SIRENS)} SIREN(s) chargé(s) depuis {args.html_file}")
    
    # Si aucun SIREN n'est disponible, utiliser la liste par défaut
    if not SIRENS:
        SIRENS = [
            "833059587",
            "812651164",
            "809870256",
            "819655119",
            "811291020",
            "532343761",
            "839436979",
            "841337454",
        ]
        print(f"[INFO] Utilisation de la liste par défaut: {len(SIRENS)} SIREN(s)")
        logger.info(f"Utilisation de la liste par défaut: {len(SIRENS)} SIREN(s)")
    
    # Vérification finale : si toujours aucun SIREN, arrêter
    if not SIRENS:
        print("[ERREUR] Aucun SIREN disponible pour le traitement")
        logger.error("Aucun SIREN disponible")
        sys.exit(1)
    
    # Traiter tous les SIRENs disponibles
    print(f"[INFO] {len(SIRENS)} SIREN(s) à traiter")
    logger.info(f"{len(SIRENS)} SIREN(s) à traiter")
    
    if args.mode == 'playwright':
        # Mode Playwright (impots_tva.py avec recherche SIREN)
        print("=" * 60)
        print("MODE PLAYWRIGHT (impots_tva.py avec recherche SIREN)")
        print("=" * 60)
        try:
            # Passer le chemin du fichier HTML si fourni
            html_file = args.html_file if hasattr(args, 'html_file') and args.html_file else None
            asyncio.run(main_playwright(html_file_path=html_file))
        except KeyboardInterrupt:
            logger.info("Interruption par l'utilisateur")
        except Exception as e:
            logger.error(f"Erreur : {e}")
            raise
    else:
        # Mode Selenium (tva_full_automation_fonctions.py)
        print("=" * 60)
        print("TVA MULTI-DOSSIERS + PDF + PERIODICITE + PROCHAINE ECHEANCE")
        print("=" * 60)
        print(f"[INFO] {len(SIRENS)} SIREN(s) à traiter")
        
        auto = TVAAutomation(headless=False)
        
        try:
            if not auto.setup_driver():
                print("[ERREUR] Impossible d'initialiser Chrome.")
                logger.error("Échec de l'initialisation du driver Chrome")
                sys.exit(1)
            
            print("[ETAPES] Tentative de connexion...")
            logger.info("Début de la connexion")
            if not auto.login_semi_auto(IDENTIFIANT_IMPOTS, MOTDEPASSE_IMPOTS):
                print("[ERREUR] Connexion échouée.")
                logger.error("Échec de la connexion - le navigateur a peut-être été fermé ou la connexion a échoué")
                print("[INFO] Vérifiez que:")
                print("   1. Le navigateur est resté ouvert")
                print("   2. Vous avez bien saisi vos identifiants")
                print("   3. Vous avez résolu le captcha et saisi le code SMS si demandé")
                sys.exit(1)
            
            print(f"[ETAPES] Traitement de {len(SIRENS)} SIREN(s)...")
            for idx, siren in enumerate(SIRENS, 1):
                print(f"[ETAPES] SIREN {idx}/{len(SIRENS)}: {siren}")
                auto.process_siren(siren)
            
            excel_path = auto.save_excel("tva_synthese.xlsx")
            
            print("\n" + "=" * 60)
            print("[OK] Terminé avec succès")
            print("=" * 60)
            print(f"[FICHIER] Excel : {excel_path}")
            print(f"[DOSSIER] PDF   : {PDF_DIR}")
            print("=" * 60)
            print("\n[INFO] Fermeture du navigateur...")
            
            auto.close()
            time.sleep(2)
            
            print("[INFO] Navigateur fermé. Script terminé.")
            sys.exit(0)
        
        except KeyboardInterrupt:
            print("\n[ERREUR] Script interrompu par l'utilisateur")
            auto.close()
            sys.exit(1)
        except Exception as e:
            print(f"\n[ERREUR] Erreur inattendue : {e}")
            import traceback
            print("\n[TRACEBACK COMPLET]")
            traceback.print_exc()
            logger.error(f"Erreur inattendue : {e}", exc_info=True)
            try:
                auto.close()
            except:
                pass
            sys.exit(1)

