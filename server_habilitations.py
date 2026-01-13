#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Serveur Flask simple pour exécuter le script d'export des habilitations
depuis l'interface HTML via une API REST.
"""

import os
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


@app.route('/api/export-habilitations', methods=['POST'])
def export_habilitations():
    """Lance l'export des habilitations en arrière-plan"""
    global export_status
    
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
    
    # Lancer l'export dans un thread séparé
    thread = threading.Thread(target=run_export)
    thread.daemon = True
    export_status["thread"] = thread
    export_status["start_time"] = time.time()
    thread.start()
    
    return jsonify({
        "success": True,
        "message": "Export démarré"
    })


@app.route('/api/export-status', methods=['GET'])
def get_export_status():
    """Retourne le statut de l'export en cours"""
    global export_status
    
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
    
    status = export_status.copy()
    # Ajouter le chemin complet du fichier si disponible
    if status.get("file_path"):
        status["file_path_absolute"] = os.path.abspath(status["file_path"])
        status["file_path_display"] = status["file_path"].replace(os.path.abspath(OUTPUT_DIR), "python").replace("\\", "/")
    return jsonify(status)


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
    """Télécharge le fichier généré (CSV ou XLSX)"""
    if not export_status.get("file_path") or not os.path.exists(export_status["file_path"]):
        return jsonify({
            "success": False,
            "message": "Aucun fichier disponible"
        }), 404
    
    # Détecter le type MIME
    file_ext = os.path.splitext(export_status["file_path"])[1].lower()
    mimetype = 'text/csv' if file_ext == '.csv' else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    
    return send_file(
        export_status["file_path"],
        as_attachment=True,
        download_name=os.path.basename(export_status["file_path"]),
        mimetype=mimetype
    )


def run_export():
    """Exécute le script d'export dans un thread séparé"""
    global export_status
    
    export_status["running"] = True
    export_status["progress"] = "Démarrage de l'export..."
    export_status["error"] = None
    export_status["file_path"] = None
    
    try:
        import sys
        import logging
        logger = logging.getLogger(__name__)
        
        sys.path.insert(0, OUTPUT_DIR)
        
        # Lister les fichiers avant l'export
        before_files = set()
        try:
            for f in os.listdir(OUTPUT_DIR):
                if f.lower().endswith(('.csv', '.xlsx', '.xls')):
                    before_files.add(os.path.join(OUTPUT_DIR, f))
        except Exception as e:
            logger.warning(f"Erreur listage fichiers avant: {e}")
        
        from export_habilitations_api import export_habilitations
        
        export_status["progress"] = "Lancement du navigateur..."
        logger.info("Lancement de l'export...")
        
        # Exécuter la fonction d'export
        out_file = export_habilitations()
        
        # Vérifier si un fichier a été retourné
        if out_file and os.path.exists(out_file):
            export_status["file_path"] = out_file
            file_ext = os.path.splitext(out_file)[1].lower()
            export_status["progress"] = f"Export terminé avec succès ({file_ext.upper()})"
            logger.info(f"Fichier trouvé: {out_file}")
        else:
            # Chercher le dernier fichier téléchargé (CSV ou XLSX)
            export_status["progress"] = "Recherche du fichier téléchargé..."
            logger.info("Recherche du fichier téléchargé...")
            
            time.sleep(2)  # Attendre un peu pour que le téléchargement se termine
            
            # Chercher tous les fichiers possibles
            all_files = []
            patterns = [
                "habilitations_impots_*.csv",
                "habilitations_impots_*.xlsx",
                "habilitations_impots_*.xls",
                "*.csv",  # Fichiers CSV génériques
                "*.xlsx",  # Fichiers XLSX génériques
                "*.xls"   # Fichiers XLS génériques
            ]
            
            for pattern in patterns:
                try:
                    files = list(Path(OUTPUT_DIR).glob(pattern))
                    all_files.extend(files)
                except Exception as e:
                    logger.warning(f"Erreur recherche pattern {pattern}: {e}")
            
            # Filtrer pour ne garder que les nouveaux fichiers
            new_files = [f for f in all_files if str(f) not in before_files]
            
            if new_files:
                # Prendre le plus récent
                latest_file = max(new_files, key=lambda p: p.stat().st_mtime)
                export_status["file_path"] = str(latest_file)
                file_ext = os.path.splitext(latest_file)[1].lower()
                export_status["progress"] = f"Export terminé avec succès ({file_ext.upper()})"
                logger.info(f"Fichier détecté: {latest_file}")
            else:
                # Si aucun nouveau fichier, prendre le plus récent de tous
                if all_files:
                    latest_file = max(all_files, key=lambda p: p.stat().st_mtime)
                    export_status["file_path"] = str(latest_file)
                    file_ext = os.path.splitext(latest_file)[1].lower()
                    export_status["progress"] = f"Export terminé avec succès ({file_ext.upper()})"
                    logger.info(f"Fichier le plus récent trouvé: {latest_file}")
                else:
                    raise Exception("Aucun fichier généré (CSV/XLSX). Vérifiez que le téléchargement s'est bien effectué.")
        
    except Exception as e:
        import traceback
        error_details = traceback.format_exc()
        logger.error(f"Erreur export: {e}\n{error_details}")
        export_status["error"] = str(e)
        export_status["progress"] = f"Erreur : {str(e)}"
    finally:
        export_status["running"] = False


@app.route('/api/health', methods=['GET'])
def health():
    """Vérifie que le serveur fonctionne"""
    return jsonify({"status": "ok"})


if __name__ == '__main__':
    # Support pour Railway et autres services cloud (utilise PORT de l'environnement)
    port = int(os.environ.get('PORT', 5000))
    host = os.environ.get('HOST', '0.0.0.0')  # 0.0.0.0 pour accepter les connexions externes
    
    print("=" * 70)
    print("SERVEUR API HABILITATIONS")
    print("=" * 70)
    print(f"Dossier de sortie : {OUTPUT_DIR}")
    print(f"Le serveur écoute sur http://{host}:{port}")
    print("Appuyez sur Ctrl+C pour arrêter")
    print("=" * 70)
    
    app.run(host=host, port=port, debug=False)

