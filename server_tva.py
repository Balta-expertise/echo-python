#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Serveur Flask pour exécuter le script d'export TVA
depuis l'interface HTML via une API REST.
"""

import os
import sys
import json
import subprocess
import threading
import time
from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
from pathlib import Path

app = Flask(__name__)
CORS(app)  # Permet les requêtes depuis le navigateur

# Dossier de sortie
OUTPUT_DIR = os.path.abspath(os.path.dirname(__file__) or os.getcwd())

# État de l'export en cours
export_status = {
    "running": False,
    "progress": "",
    "error": None,
    "file_path": None,
    "thread": None,
    "start_time": None
}


def extract_sirens_from_html(html_file_path):
    """
    Extrait les SIREN des clients depuis le fichier HTML.
    Cherche la variable JavaScript 'clients' et extrait les propriétés 'siren'.
    """
    import re
    
    try:
        with open(html_file_path, 'r', encoding='utf-8') as f:
            content = f.read()
        
        # Chercher les SIREN dans le format: siren: "123456789" ou siren: '123456789'
        # Pattern plus robuste pour capturer les SIREN
        siren_patterns = [
            r'siren\s*:\s*["\']([0-9]{9})["\']',  # Format: siren: "123456789"
            r'"siren"\s*:\s*["\']([0-9]{9})["\']',  # Format: "siren": "123456789"
            r"'siren'\s*:\s*['\"]([0-9]{9})['\"]"  # Format: 'siren': '123456789'
        ]
        
        sirens = set()  # Utiliser un set pour éviter les doublons
        
        for pattern in siren_patterns:
            matches = re.findall(pattern, content)
            for match in matches:
                if len(match) == 9 and match.isdigit():
                    sirens.add(match)
        
        sirens_list = sorted(list(sirens))
        print(f"[SERVER] {len(sirens_list)} SIREN(s) extrait(s) du fichier HTML", flush=True)
        if sirens_list:
            print(f"[SERVER] SIREN trouvés (5 premiers): {sirens_list[:5]}{'...' if len(sirens_list) > 5 else ''}", flush=True)
        
        return sirens_list
        
    except Exception as e:
        print(f"[SERVER] Erreur lors de l'extraction des SIREN du fichier HTML: {e}", flush=True)
        return []


def find_html_file():
    """
    Trouve le fichier HTML "Projet ECHO.html" dans le dossier cursor/.
    """
    html_file_path = None
    
    # Essayer plusieurs chemins possibles pour le dossier cursor/
    possible_cursor_dirs = []
    
    # 1. Chemin absolu depuis le répertoire utilisateur (le plus fiable)
    user_profile = os.path.expanduser("~")
    possible_cursor_dirs.append(os.path.join(user_profile, "BALTA Dropbox", "Jules POUJOL", "Balta", "cursor"))
    
    # 2. Même niveau que python/ (Desktop/Balta/cursor/) - au cas où
    parent_dir = os.path.dirname(OUTPUT_DIR)
    possible_cursor_dirs.append(os.path.join(parent_dir, "cursor"))
    
    # 3. Si OUTPUT_DIR contient "Jules POUJOL", reconstruire le chemin
    parts = OUTPUT_DIR.split(os.sep)
    if "Jules POUJOL" in parts:
        for i, part in enumerate(parts):
            if part == "Jules POUJOL" and i + 1 < len(parts) and parts[i + 1] == "Balta":
                base_path = os.sep.join(parts[:i + 2])  # Jusqu'à "Jules POUJOL/Balta"
                possible_cursor_dirs.append(os.path.join(base_path, "cursor"))
                break
    
    for cursor_dir in possible_cursor_dirs:
        if os.path.exists(cursor_dir):
            # Chercher "Projet ECHO.html"
            html_file = os.path.join(cursor_dir, "Projet ECHO.html")
            if os.path.exists(html_file):
                html_file_path = html_file
                print(f"[SERVER] ✓ Fichier HTML trouvé: {html_file_path}", flush=True)
                break
    
    return html_file_path


@app.route('/api/export-tva', methods=['POST'])
def export_tva():
    """Lance l'export TVA en arrière-plan"""
    global export_status
    
    # Récupérer les SIREN depuis la requête
    data = request.get_json() or {}
    sirens = data.get('sirens', [])
    
    print(f"[SERVER] Requête reçue avec {len(sirens)} SIREN(s)", flush=True)
    if sirens:
        print(f"[SERVER] SIREN reçus (5 premiers): {sirens[:5]}{'...' if len(sirens) > 5 else ''}", flush=True)
    
    # Vérifier si un thread est vraiment en cours d'exécution
    if export_status.get("thread") and export_status["thread"].is_alive():
        return jsonify({
            "success": False,
            "message": "Un export est déjà en cours"
        }), 400
    
    # Vérifier si l'export est marqué comme en cours mais le thread est mort
    if export_status["running"]:
        # Le thread est mort mais l'état n'a pas été réinitialisé
        # Réinitialiser l'état
        export_status["running"] = False
        export_status["thread"] = None
        export_status["start_time"] = None
    
    # Stocker les SIREN dans l'état pour les passer au script
    export_status["sirens"] = sirens
    
    # Lancer l'export dans un thread séparé avec les SIREN
    thread = threading.Thread(target=run_export, args=(sirens,))
    thread.daemon = True
    export_status["thread"] = thread
    export_status["start_time"] = time.time()
    thread.start()
    
    return jsonify({
        "success": True,
        "message": f"Export TVA démarré pour {len(sirens)} SIREN(s)" if sirens else "Export TVA démarré (SIREN depuis le script)"
    })


def run_export(sirens=None):
    """Exécute le script d'export TVA"""
    global export_status
    
    export_status["running"] = True
    export_status["progress"] = "Démarrage de l'export TVA..."
    export_status["error"] = None
    export_status["file_path"] = None
    
    process = None
    sirens_file = None
    try:
        # Chemin vers le script
        script_path = os.path.join(OUTPUT_DIR, "tva_combined.py")
        
        if not os.path.exists(script_path):
            raise FileNotFoundError(f"Script non trouvé : {script_path}")
        
        # Utiliser les SIREN de la requête (depuis localStorage) en priorité
        # Sinon, extraire depuis le fichier HTML
        cleaned_sirens = []
        
        if sirens and len(sirens) > 0:
            # Nettoyer les SIREN (garder uniquement les chiffres, 9 caractères)
            import re
            for siren in sirens:
                siren_clean = re.sub(r'\D', '', str(siren))
                if len(siren_clean) == 9:
                    cleaned_sirens.append(siren_clean)
            print(f"[SERVER] {len(cleaned_sirens)} SIREN(s) reçu(s) depuis la requête (localStorage)", flush=True)
        
        # Si aucun SIREN n'a été fourni dans la requête, extraire depuis le fichier HTML
        if not cleaned_sirens:
            html_file_path = find_html_file()
            if html_file_path and os.path.exists(html_file_path):
                cleaned_sirens = extract_sirens_from_html(html_file_path)
                print(f"[SERVER] {len(cleaned_sirens)} SIREN(s) extrait(s) depuis le fichier HTML", flush=True)
            else:
                print("[SERVER] ⚠ Fichier HTML non trouvé, impossible d'extraire les SIREN", flush=True)
        
        # Créer un fichier JSON temporaire avec les SIREN si disponibles
        if cleaned_sirens:
            sirens_file = os.path.join(OUTPUT_DIR, "sirens_temp.json")
            with open(sirens_file, 'w', encoding='utf-8') as f:
                json.dump(cleaned_sirens, f)
            print(f"[SERVER] {len(cleaned_sirens)} SIREN(s) utilisé(s) pour l'export", flush=True)
            print(f"[SERVER] Fichier SIREN créé: {sirens_file}", flush=True)
        else:
            sirens_file = None
            print("[SERVER] Aucun SIREN valide trouvé, utilisation des SIREN du script", flush=True)
        
        export_status["progress"] = "Initialisation du navigateur..."
        time.sleep(1)  # Petite pause pour que le message s'affiche
        
        # Exécuter le script avec Popen pour avoir plus de contrôle
        # Utiliser stderr=subprocess.STDOUT pour combiner stdout et stderr
        # Passer le fichier HTML et le fichier SIREN en argument si disponible
        print(f"[SERVER] Lancement du script: {script_path}", flush=True)
        # Utiliser le même interpréteur Python que celui qui exécute ce script
        import sys
        python_cmd = sys.executable  # Utilise python3 (celui qui exécute server_tva.py)
        cmd = [python_cmd, script_path, "--mode", "playwright"]
        
        # Trouver le fichier HTML pour la mise à jour des résultats
        html_file_path = find_html_file()
        
        # Passer le fichier SIREN si disponible (priorité sur HTML)
        if sirens_file and os.path.exists(sirens_file):
            cmd.append("--sirens-file")
            cmd.append(sirens_file)
            print(f"[SERVER] Fichier SIREN passé au script: {sirens_file}", flush=True)
        
        # Passer aussi le fichier HTML pour la mise à jour des résultats
        if html_file_path and os.path.exists(html_file_path):
            cmd.append("--html-file")
            cmd.append(html_file_path)
            print(f"[SERVER] Fichier HTML passé au script: {html_file_path}", flush=True)
        else:
            print(f"[SERVER] ⚠ Fichier HTML non trouvé ou non accessible, les résultats ne seront pas ajoutés au HTML", flush=True)
        
        process = subprocess.Popen(
            cmd,
            cwd=OUTPUT_DIR,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,  # Rediriger stderr vers stdout
            text=True,
            bufsize=1,
            universal_newlines=True,
            encoding='utf-8',
            errors='replace'  # Remplacer les caractères non-encodables
        )
        
        print(f"[SERVER] Script lancé avec PID: {process.pid}", flush=True)
        export_status["progress"] = "Script en cours d'exécution... Connectez-vous dans le navigateur qui s'est ouvert."
        time.sleep(1)  # Petite pause pour que le message s'affiche
        
        # Attendre la fin du processus avec timeout et mise à jour périodique
        start_wait = time.time()
        last_progress_update = start_wait
        
        # Utiliser une liste pour partager la variable entre threads
        progress_data = {"last_update": start_wait}
        
        def update_progress_periodically():
            """Thread pour mettre à jour la progression"""
            while process.poll() is None:
                time.sleep(5)  # Vérifier toutes les 5 secondes
                if process.poll() is None:  # Vérifier que le processus est toujours en cours
                    elapsed = time.time() - start_wait
                    elapsed_min = int(elapsed / 60)
                    elapsed_sec = int(elapsed % 60)
                    
                    # Mettre à jour toutes les 10 secondes
                    if time.time() - progress_data["last_update"] >= 10:
                        export_status["progress"] = f"Script en cours d'exécution... ({elapsed_min}min {elapsed_sec}s) - Connectez-vous dans le navigateur si nécessaire."
                        progress_data["last_update"] = time.time()
        
        progress_thread = threading.Thread(target=update_progress_periodically)
        progress_thread.daemon = True
        progress_thread.start()
        
        # Lire la sortie en temps réel pour les logs
        output_lines = []
        
        def read_output():
            """Lit la sortie du processus ligne par ligne et l'affiche dans les logs"""
            try:
                for line in iter(process.stdout.readline, ''):
                    if line:
                        line_clean = line.rstrip()
                        if line_clean:  # Ignorer les lignes vides
                            output_lines.append(line_clean)
                            # Afficher dans les logs du serveur en temps réel (visible dans le terminal Flask)
                            print(f"[SCRIPT TVA] {line_clean}", flush=True)
                            # Mettre à jour le statut si on détecte des messages importants
                            if "Connexion détectée" in line_clean or "[OK]" in line_clean:
                                export_status["progress"] = f"Connexion réussie - {line_clean[:100]}"
                            elif "ERREUR" in line_clean.upper() or "ERROR" in line_clean.upper():
                                export_status["progress"] = f"Erreur détectée: {line_clean[:100]}"
                            elif "Driver Chrome initialisé" in line_clean:
                                export_status["progress"] = "Navigateur initialisé, attente de la connexion..."
            except Exception as e:
                print(f"[SERVER] Erreur lors de la lecture de la sortie: {e}", flush=True)
                import traceback
                traceback.print_exc()
        
        # Thread pour lire la sortie en temps réel
        output_thread = threading.Thread(target=read_output)
        output_thread.daemon = True
        output_thread.start()
        
        # Attendre la fin du processus avec timeout
        try:
            process.wait(timeout=3600)  # 1 heure max
            
            # Attendre que le thread de lecture se termine (max 5 secondes)
            output_thread.join(timeout=5)
            
            # Récupérer toute la sortie
            stdout = '\n'.join(output_lines)
            stderr = ""  # Déjà redirigé vers stdout
            
            print(f"[SERVER] Script terminé avec code de retour: {process.returncode}", flush=True)
            print(f"[SERVER] Nombre de lignes de sortie: {len(output_lines)}", flush=True)
            
            # Le script s'est terminé
            export_status["progress"] = "Script terminé, traitement des résultats..."
            
            if process.returncode != 0:
                error_msg = stdout or "Erreur inconnue"
                # Afficher l'erreur complète dans les logs du serveur
                print(f"[SERVER] ===== ERREUR DÉTECTÉE (code {process.returncode}) =====", flush=True)
                print(error_msg, flush=True)
                print("[SERVER] =================================================", flush=True)
                # Ne pas limiter la taille du message d'erreur - on veut voir toute l'erreur
                # Limiter à 10000 caractères pour éviter des messages trop longs mais garder assez d'infos
                if len(error_msg) > 10000:
                    error_msg = error_msg[:10000] + "\n... (message tronqué à 10000 caractères - voir les logs du serveur pour le message complet)"
                raise Exception(f"Erreur lors de l'exécution (code {process.returncode}):\n{error_msg}")
            
            # Vérifier la sortie pour détecter des messages d'erreur
            if stdout:
                print(f"[SERVER] Sortie du script ({len(stdout)} caractères)", flush=True)
                if "ERREUR" in stdout.upper() or "ERROR" in stdout.upper():
                    export_status["progress"] = "Avertissement détecté dans la sortie du script"
                    print("[SERVER] Avertissement détecté dans la sortie", flush=True)
                elif "[OK] Terminé" in stdout or "Terminé avec succès" in stdout:
                    export_status["progress"] = "Script terminé avec succès"
                    print("[SERVER] Script terminé avec succès", flush=True)
            
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise Exception("Timeout : le script a pris plus d'1 heure. Il a été arrêté.")
        
        export_status["progress"] = "Recherche du fichier Excel généré..."
        
        # Chercher le fichier Excel généré
        excel_files = list(Path(OUTPUT_DIR).glob("tva_synthese.xlsx"))
        
        if not excel_files:
            # Chercher d'autres fichiers Excel récents (créés dans les 10 dernières minutes)
            now = time.time()
            excel_files = [
                p for p in Path(OUTPUT_DIR).glob("*.xlsx")
                if (now - p.stat().st_mtime) < 600  # 10 minutes
            ]
            excel_files = sorted(excel_files, key=lambda p: p.stat().st_mtime, reverse=True)
        
        if excel_files:
            export_status["file_path"] = str(excel_files[0])
            export_status["progress"] = f"Fichier généré : {excel_files[0].name}"
        else:
            raise FileNotFoundError("Aucun fichier Excel généré. Vérifiez les logs du script.")
        
    except subprocess.TimeoutExpired:
        if process:
            process.kill()
            process.wait()
        export_status["error"] = "Timeout : le script a pris plus d'1 heure"
        export_status["progress"] = "Timeout : le script a été arrêté"
    except Exception as e:
        if process and process.poll() is None:
            process.kill()
            process.wait()
        error_msg = str(e)
        if len(error_msg) > 500:
            error_msg = error_msg[:500] + "... (message tronqué)"
        export_status["error"] = error_msg
        export_status["progress"] = f"Erreur : {error_msg}"
    finally:
        export_status["running"] = False
        # Nettoyer le fichier SIREN temporaire s'il existe
        if sirens_file and os.path.exists(sirens_file):
            try:
                os.remove(sirens_file)
                print(f"[SERVER] Fichier SIREN temporaire supprimé: {sirens_file}", flush=True)
            except Exception as e:
                print(f"[SERVER] Erreur lors de la suppression du fichier SIREN: {e}", flush=True)


@app.route('/api/export-status', methods=['GET'])
def get_export_status():
    """Retourne l'état de l'export en cours"""
    global export_status
    
    try:
        # Vérifier si le thread est toujours vivant
        if export_status.get("thread") and not export_status["thread"].is_alive():
            # Le thread est mort, réinitialiser l'état
            if export_status["running"]:
                export_status["running"] = False
                if not export_status.get("error"):
                    export_status["error"] = "Le processus s'est arrêté de manière inattendue"
        
        # Vérifier le timeout (plus de 2 heures = considéré comme bloqué)
        if export_status.get("start_time") and export_status["running"]:
            elapsed = time.time() - export_status["start_time"]
            if elapsed > 7200:  # 2 heures
                export_status["running"] = False
                export_status["error"] = "Timeout : l'export a pris plus de 2 heures"
                export_status["thread"] = None
                export_status["start_time"] = None
        
        # Créer une copie pour éviter les problèmes de thread safety
        status_copy = {
            "running": export_status.get("running", False),
            "progress": export_status.get("progress", ""),
            "error": export_status.get("error"),
            "file_path": export_status.get("file_path")
        }
        
        return jsonify(status_copy)
    except Exception as e:
        # En cas d'erreur, retourner un statut d'erreur
        import traceback
        error_msg = str(e)
        print(f"Erreur dans get_export_status: {error_msg}")
        print(traceback.format_exc())
        return jsonify({
            "running": False,
            "progress": "",
            "error": f"Erreur serveur : {error_msg}",
            "file_path": None
        }), 500


@app.route('/api/reset-export', methods=['POST'])
def reset_export():
    """Réinitialise l'état de l'export (pour débloquer si nécessaire)"""
    global export_status
    
    # Vérifier si un thread est vraiment en cours
    if export_status.get("thread") and export_status["thread"].is_alive():
        return jsonify({
            "success": False,
            "message": "Impossible de réinitialiser : un export est vraiment en cours"
        }), 400
    
    # Réinitialiser l'état
    export_status["running"] = False
    export_status["progress"] = ""
    export_status["error"] = None
    export_status["thread"] = None
    export_status["start_time"] = None
    # Garder file_path pour permettre le téléchargement
    
    return jsonify({
        "success": True,
        "message": "État de l'export réinitialisé"
    })


@app.route('/api/download-file', methods=['GET'])
def download_file():
    """Télécharge le fichier Excel généré"""
    global export_status
    
    file_path = export_status.get("file_path")
    
    if not file_path or not os.path.exists(file_path):
        return jsonify({
            "success": False,
            "message": "Fichier non disponible"
        }), 404
    
    return send_file(
        file_path,
        as_attachment=True,
        download_name=os.path.basename(file_path),
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )


@app.route('/api/fetch-echeances', methods=['POST'])
def fetch_echeances():
    """Lance la récupération des dates d'échéance TVA en arrière-plan"""
    global export_status
    
    # Récupérer les SIREN depuis la requête
    data = request.get_json() or {}
    sirens = data.get('sirens', [])
    
    print(f"[SERVER] Requête récupération échéances avec {len(sirens)} SIREN(s)", flush=True)
    if sirens:
        print(f"[SERVER] SIREN reçus (5 premiers): {sirens[:5]}{'...' if len(sirens) > 5 else ''}", flush=True)
    
    # Vérifier si un thread est vraiment en cours d'exécution
    if export_status.get("thread") and export_status["thread"].is_alive():
        return jsonify({
            "success": False,
            "message": "Un export est déjà en cours"
        }), 400
    
    # Vérifier si l'export est marqué comme en cours mais le thread est mort
    if export_status["running"]:
        export_status["running"] = False
        export_status["thread"] = None
        export_status["start_time"] = None
    
    # Stocker les SIREN dans l'état
    export_status["sirens"] = sirens
    
    # Lancer la récupération dans un thread séparé
    thread = threading.Thread(target=run_echeances_fetch, args=(sirens,))
    thread.daemon = True
    export_status["thread"] = thread
    export_status["start_time"] = time.time()
    thread.start()
    
    return jsonify({
        "success": True,
        "message": f"Récupération des échéances démarrée pour {len(sirens)} SIREN(s)"
    })


def run_echeances_fetch(sirens=None):
    """Exécute le script de récupération des dates d'échéance"""
    global export_status
    
    export_status["running"] = True
    export_status["progress"] = "Démarrage de la récupération des dates d'échéance..."
    export_status["error"] = None
    export_status["file_path"] = None
    export_status["results"] = None
    
    process = None
    sirens_file = None
    try:
        # Chemin vers le script
        script_path = os.path.join(OUTPUT_DIR, "simple_tva_echeance_multi_siret_v4.py")
        
        if not os.path.exists(script_path):
            raise FileNotFoundError(f"Script non trouvé : {script_path}")
        
        # Nettoyer les SIREN (garder uniquement les chiffres)
        import re
        cleaned_sirens = []
        if sirens and len(sirens) > 0:
            for siren in sirens:
                siren_clean = re.sub(r'\D', '', str(siren))
                # Accepter SIREN (9 chiffres) ou SIRET (14 chiffres)
                if len(siren_clean) == 9 or len(siren_clean) == 14:
                    cleaned_sirens.append(siren_clean)
            print(f"[SERVER] {len(cleaned_sirens)} SIREN/SIRET(s) reçu(s) depuis la requête", flush=True)
        
        # Si aucun SIREN n'a été fourni, extraire depuis le fichier HTML
        if not cleaned_sirens:
            html_file_path = find_html_file()
            if html_file_path and os.path.exists(html_file_path):
                cleaned_sirens = extract_sirens_from_html(html_file_path)
                print(f"[SERVER] {len(cleaned_sirens)} SIREN(s) extrait(s) depuis le fichier HTML", flush=True)
            else:
                print("[SERVER] ⚠ Fichier HTML non trouvé, impossible d'extraire les SIREN", flush=True)
        
        if not cleaned_sirens:
            raise ValueError("Aucun SIREN/SIRET valide trouvé")
        
        # Créer un fichier JSON temporaire avec les SIREN/SIRET
        sirens_file = os.path.join(OUTPUT_DIR, "sirens_echeances_temp.json")
        with open(sirens_file, 'w', encoding='utf-8') as f:
            json.dump(cleaned_sirens, f, indent=2)
        print(f"[SERVER] {len(cleaned_sirens)} SIREN/SIRET(s) utilisé(s) pour la récupération des échéances", flush=True)
        print(f"[SERVER] Fichier JSON créé: {sirens_file}", flush=True)
        print(f"[SERVER] Contenu du fichier (premiers SIREN): {cleaned_sirens[:10]}{'...' if len(cleaned_sirens) > 10 else ''}", flush=True)
        
        export_status["progress"] = "Initialisation du navigateur..."
        time.sleep(1)
        
        # Exécuter le script
        import sys
        python_cmd = sys.executable
        cmd = [python_cmd, script_path, "--sir", sirens_file, "--json-output"]
        
        print(f"[SERVER] Lancement du script: {script_path}", flush=True)
        
        # Préparer l'environnement pour permettre l'ouverture du navigateur
        env = os.environ.copy()
        
        # Sur macOS, s'assurer que le processus a accès à l'environnement graphique
        if sys.platform == 'darwin':  # macOS
            # S'assurer que DISPLAY n'est pas défini (macOS n'utilise pas X11)
            env.pop('DISPLAY', None)
            # Ajouter les variables pour permettre l'ouverture de fenêtres
            env['HOME'] = os.path.expanduser('~')
            # S'assurer que le processus peut accéder à l'environnement graphique
            # En utilisant launchd sur macOS, on doit s'assurer que le processus est dans la bonne session
            env['__CF_USER_TEXT_ENCODING'] = os.environ.get('__CF_USER_TEXT_ENCODING', '0x1F5:0x0:0x0')
        
        # Sur macOS, essayer d'abord avec subprocess normal
        # Si ça ne fonctionne pas (navigateur ne s'ouvre pas), on utilisera osascript
        use_osascript = False
        if sys.platform == 'darwin':
            # Vérifier si on peut utiliser osascript (meilleure compatibilité graphique)
            # On va utiliser osascript pour garantir l'accès à l'environnement graphique
            use_osascript = True
        
        if use_osascript:
            # Utiliser osascript pour lancer le script dans un terminal
            # Cela garantit l'accès à l'environnement graphique sur macOS
            script_cmd = f"cd '{OUTPUT_DIR}' && {python_cmd} '{script_path}' --sir '{sirens_file}' --json-output"
            applescript = f'''
            tell application "Terminal"
                activate
                do script "{script_cmd}"
            end tell
            '''
            
            # Exécuter osascript
            subprocess.Popen(['osascript', '-e', applescript])
            print(f"[SERVER] Script lancé dans un nouveau terminal via osascript (macOS)", flush=True)
            export_status["progress"] = "Script lancé dans un terminal séparé. Surveillez le terminal pour voir l'exécution et le navigateur."
            time.sleep(3)  # Attendre que le terminal s'ouvre
            
            # Surveiller le fichier de résultats
            results_file = os.path.join(OUTPUT_DIR, "echeances_results.json")
            max_wait = 3600  # 1 heure max
            start_time = time.time()
            last_progress_update = start_time
            
            while time.time() - start_time < max_wait:
                if os.path.exists(results_file):
                    # Le script est terminé, lire les résultats
                    try:
                        with open(results_file, 'r', encoding='utf-8') as f:
                            results = json.load(f)
                            if not isinstance(results, list):
                                results = [results]
                        export_status["results"] = results
                        export_status["progress"] = f"Récupération terminée : {len(results)} résultat(s)"
                        export_status["running"] = False  # IMPORTANT : marquer comme terminé
                        print(f"[SERVER] Résultats récupérés depuis le fichier: {len(results)} résultat(s)", flush=True)
                        print(f"[SERVER] Statut mis à jour: running=False", flush=True)
                        return  # Sortir car on a terminé avec succès
                    except Exception as e:
                        print(f"[SERVER] Erreur lors de la lecture des résultats: {e}", flush=True)
                
                # Mettre à jour le statut toutes les 10 secondes
                if time.time() - last_progress_update >= 10:
                    elapsed = int(time.time() - start_time)
                    export_status["progress"] = f"Script en cours d'exécution... ({elapsed}s) - Surveillez le terminal et le navigateur."
                    last_progress_update = time.time()
                
                time.sleep(2)  # Vérifier toutes les 2 secondes
            
            # Timeout atteint
            export_status["running"] = False  # IMPORTANT : marquer comme terminé même en cas de timeout
            export_status["error"] = "Timeout : le script a pris plus d'1 heure"
            raise Exception("Timeout : le script a pris plus d'1 heure")
        
        # Pour les autres systèmes ou si osascript n'est pas disponible
        # Utiliser start_new_session=False pour que le processus hérite de la session
        # Cela permet l'accès à l'environnement graphique sur macOS
        process = subprocess.Popen(
            cmd,
            cwd=OUTPUT_DIR,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            universal_newlines=True,
            encoding='utf-8',
            errors='replace',
            env=env,
            start_new_session=False  # Important : hériter de la session pour accès graphique
        )
        
        print(f"[SERVER] Script lancé avec PID: {process.pid}", flush=True)
        export_status["progress"] = "Script en cours d'exécution... Connectez-vous dans le navigateur qui s'est ouvert."
        time.sleep(1)
        
        # Lire la sortie en temps réel
        output_lines = []
        for line in iter(process.stdout.readline, ''):
            if line:
                line_clean = line.rstrip()
                if line_clean:
                    output_lines.append(line_clean)
                    print(f"[SCRIPT ECHEANCES] {line_clean}", flush=True)
        
        # Attendre la fin du processus
        process.wait(timeout=3600)  # 1 heure max
        
        stdout = '\n'.join(output_lines)
        print(f"[SERVER] Script terminé avec code de retour: {process.returncode}", flush=True)
        
        if process.returncode != 0:
            error_msg = stdout or "Erreur inconnue"
            raise Exception(f"Erreur lors de l'exécution (code {process.returncode}):\n{error_msg[:1000]}")
        
        # Parser les résultats depuis la sortie
        # Le script affiche les résultats en JSON entre "=== JSON RESULTS ===" et "=== END JSON ==="
        results = []
        in_json_section = False
        json_lines = []
        
        for line in output_lines:
            if "=== JSON RESULTS ===" in line:
                in_json_section = True
                continue
            elif "=== END JSON ===" in line:
                in_json_section = False
                # Parser le JSON
                if json_lines:
                    try:
                        json_str = '\n'.join(json_lines)
                        results = json.loads(json_str)
                        if not isinstance(results, list):
                            results = [results]
                        break
                    except Exception as e:
                        print(f"[SERVER] Erreur lors du parsing JSON: {e}", flush=True)
                json_lines = []
            elif in_json_section:
                json_lines.append(line)
        
        # Si aucun résultat n'a été trouvé dans la sortie, chercher dans un fichier de sortie
        if not results:
            # Chercher le fichier JSON généré par le script
            json_file = os.path.join(OUTPUT_DIR, "echeances_results.json")
            if os.path.exists(json_file):
                try:
                    with open(json_file, 'r', encoding='utf-8') as f:
                        results = json.load(f)
                        if not isinstance(results, list):
                            results = [results]
                    print(f"[SERVER] Résultats lus depuis le fichier: {json_file}", flush=True)
                except Exception as e:
                    print(f"[SERVER] Erreur lors de la lecture du fichier JSON: {e}", flush=True)
        
        export_status["results"] = results
        export_status["progress"] = f"Récupération terminée : {len(results)} résultat(s)"
        
    except subprocess.TimeoutExpired:
        if process:
            process.kill()
            process.wait()
        export_status["error"] = "Timeout : le script a pris plus d'1 heure"
        export_status["progress"] = "Timeout : le script a été arrêté"
    except Exception as e:
        if process and process.poll() is None:
            process.kill()
            process.wait()
        error_msg = str(e)
        if len(error_msg) > 500:
            error_msg = error_msg[:500] + "... (message tronqué)"
        export_status["error"] = error_msg
        export_status["progress"] = f"Erreur : {error_msg}"
    finally:
        export_status["running"] = False
        # Nettoyer le fichier SIREN temporaire
        if sirens_file and os.path.exists(sirens_file):
            try:
                os.remove(sirens_file)
                print(f"[SERVER] Fichier SIREN temporaire supprimé: {sirens_file}", flush=True)
            except Exception as e:
                print(f"[SERVER] Erreur lors de la suppression du fichier SIREN: {e}", flush=True)


@app.route('/api/echeances-results', methods=['GET'])
def get_echeances_results():
    """Retourne les résultats de la récupération des échéances"""
    global export_status
    
    results = export_status.get("results")
    if results is None:
        return jsonify({
            "success": False,
            "message": "Aucun résultat disponible"
        }), 404
    
    return jsonify({
        "success": True,
        "results": results
    })


@app.route('/api/health', methods=['GET'])
def health():
    """Health check"""
    return jsonify({"status": "ok"})


if __name__ == '__main__':
    # Support pour Railway et autres services cloud (utilise PORT de l'environnement)
    port = int(os.environ.get('PORT', 5001))
    host = os.environ.get('HOST', '0.0.0.0')  # 0.0.0.0 pour accepter les connexions externes
    
    print("=" * 60)
    print("Serveur Flask pour export TVA")
    print("=" * 60)
    print(f"URL: http://{host}:{port}")
    print("=" * 60)
    app.run(host=host, port=port, debug=False)
