from flask import Flask, request, jsonify, render_template
from flask_cors import CORS
import requests
import os
import json
import re
from dotenv import load_dotenv
from datetime import datetime, timedelta

# ========== CONFIGURATION ==========
load_dotenv()

app = Flask(__name__)
CORS(app)

# Variables d'environnement
GLPI_API_URL = os.getenv("GLPI_API_URL", "https://support.adapei42.fr/apirest.php")
GLPI_APP_TOKEN = os.getenv("GLPI_APP_TOKEN")
GLPI_USER = os.getenv("GLPI_USER")
GLPI_PASSWORD = os.getenv("GLPI_PASSWORD")
MISTRAL_API_KEY = os.getenv("MISTRAL_API_KEY")
MISTRAL_MODEL = os.getenv("MISTRAL_MODEL", "mistral-tiny")

# Variables globales
current_session_token = None
glpi_categories = []
glpi_locations = []
glpi_statuses = []
glpi_urgencies = []
last_data_update = None

# ========== FONCTIONS GLPI ==========
def get_glpi_session_token():
    global current_session_token
    if current_session_token:
        return current_session_token

    if not all([GLPI_API_URL, GLPI_APP_TOKEN, GLPI_USER, GLPI_PASSWORD]):
        raise Exception("Variables d'environnement manquantes")

    headers = {"App-Token": GLPI_APP_TOKEN, "Content-Type": "application/json"}
    data = {"login": GLPI_USER, "password": GLPI_PASSWORD}

    try:
        response = requests.post(f"{GLPI_API_URL}/initSession", headers=headers, json=data, timeout=10)
        response.raise_for_status()
        current_session_token = response.json().get("session_token")
        return current_session_token
    except Exception as e:
        raise Exception(f"Erreur GLPI: {str(e)}")

def get_glpi_dropdown(endpoint):
    try:
        session_token = get_glpi_session_token()
        headers = {"App-Token": GLPI_APP_TOKEN, "Session-Token": session_token, "Content-Type": "application/json"}
        response = requests.get(f"{GLPI_API_URL}/{endpoint}", headers=headers, timeout=10)
        response.raise_for_status()
        return [item["name"] for item in response.json()]
    except Exception:
        return []

def update_glpi_data():
    global glpi_categories, glpi_locations, glpi_statuses, glpi_urgencies, last_data_update
    if last_data_update and (datetime.now() - last_data_update) < timedelta(hours=1):
        return
    try:
        glpi_categories = get_glpi_dropdown("Dropdowns/ItilCategory") or ["Service Informatique", "RH"]
        glpi_locations = get_glpi_dropdown("Dropdowns/Location") or ["Siège", "ESAT"]
        glpi_statuses = ["nouveau", "en attente", "en cours", "planifié", "résolu", "fermé"]
        glpi_urgencies = ["1 (faible)", "2 (moyenne)", "3 (haute)", "4 (très haute)", "5 (critique)"]
        last_data_update = datetime.now()
    except Exception as e:
        glpi_categories = ["Service Informatique", "RH"]
        glpi_locations = ["Siège", "ESAT"]

# ========== FONCTIONS DE TRAITEMENT ==========
def preprocess_question(question):
    replacements = {
        "combien de": "nombre de", "y a-t-il": "", "en attente": "en attente",
        "en cours": "en cours", "résolus": "résolu", "fermés": "fermé",
        "urgents": "urgent", "service info": "Service Informatique",
        "rh": "RH", "ime": "IME", "esat": "ESAT", "sessad": "SESSAD"
    }
    for old, new in replacements.items():
        question = re.sub(r'\b' + re.escape(old) + r'\b', new, question, flags=re.IGNORECASE)
    if "adapei" not in question.lower():
        question += " (contexte: Adapei 42)"
    return question

def clean_mistral_response(response):
    json_match = re.search(r'```(?\:json)?\s*({.*})\s*```', response, re.DOTALL)
    if json_match:
        return json_match.group(1)
    json_match = re.search(r'({.*})', response, re.DOTALL)
    return json_match.group(1) if json_match else response

def fix_filters(filters):
    corrected = []
    for f in filters:
        if len(f) >= 3:
            field, op, value = f[0], f[1], f[2]
            if op == "!=":
                corrected.append([field, "NOT IN", [value]])
            elif op in [">", "<", ">=", "<="] and field != "date":
                corrected.append([field, "=", value])
            else:
                corrected.append(f)
        else:
            corrected.append(f)
    return corrected

def ask_mistral(question, model=MISTRAL_MODEL):
    update_glpi_data()
    categories = ", ".join(glpi_categories)
    locations = ", ".join(glpi_locations)

    prompt = (
        f"Tu es un expert GLPI pour Adapei 42. "
        f"Catégories: {categories}. Lieux: {locations}. "
        "Règles: 1. Utilise UNIQUEMENT IN, NOT IN, ou =. 2. Pour les dates, utilise >= ou <=. "
        "Retourne UNIQUEMENT un JSON: "
        '{"endpoint": "/Ticket", "filters": [["status", "NOT IN", ["fermé", "résolu"]]], "limit": 10, "count": true, "method": "GET"}. '
        f"Question: {question}"
    )

    headers = {"Authorization": f"Bearer {MISTRAL_API_KEY}", "Content-Type": "application/json"}
    payload = {"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0.1}

    try:
        response = requests.post("https://api.mistral.ai/v1/chat/completions", headers=headers, json=payload, timeout=30)
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]
    except Exception as e:
        raise Exception(f"Erreur Mistral: {str(e)}")

def ask_glpi(question, model=MISTRAL_MODEL, limit=10):
    """
    Interroge Mistral et GLPI avec :
    - Nettoyage des réponses Mistral
    - Correction des opérateurs GLPI
    - Conversion des noms d'utilisateurs en IDs
    - Gestion des erreurs
    """
    try:
        # Étape 1: Prétraitement
        processed_question = preprocess_question(question)
        print(f"[DEBUG] Question prétraitée: {processed_question}")

        # Étape 2: Appel à Mistral
        mistral_response = ask_mistral(processed_question, model)
        print(f"[DEBUG] Réponse brute Mistral: {mistral_response}")

        # Étape 3: Nettoyage de la réponse
        mistral_response = clean_mistral_response(mistral_response)

        # Étape 4: Parsing du JSON
        try:
            glpi_query = json.loads(mistral_response)
        except json.JSONDecodeError as e:
            return {"error": f"Erreur de parsing JSON: {str(e)}. Réponse: {mistral_response}"}

        if not isinstance(glpi_query, dict) or "endpoint" not in glpi_query:
            return {"error": f"Réponse Mistral invalide: {mistral_response}"}

        # Étape 5: Correction des opérateurs
        if "filters" in glpi_query:
            corrected_filters = []
            for filter_item in glpi_query["filters"]:
                if len(filter_item) >= 3:
                    field, op, value = filter_item[0], filter_item[1], filter_item[2]
                    if op == "!=":
                        corrected_filters.append([field, "NOT IN", [value]])
                    elif op in [">", "<", ">=", "<="] and field != "date":
                        corrected_filters.append([field, "=", value])
                    else:
                        corrected_filters.append(filter_item)
                else:
                    corrected_filters.append(filter_item)
            glpi_query["filters"] = corrected_filters

        # ===== ÉTAPE 5.5 : REMPLACER LES NOMS D'UTILISATEURS PAR DES IDs =====
        if "filters" in glpi_query:
            final_filters = []
            for filter_item in glpi_query["filters"]:
                if len(filter_item) >= 3:
                    field, op, value = filter_item[0], filter_item[1], filter_item[2]

                    # Gérer les champs d'utilisateurs (liste étendue pour couvrir tous les cas)
                    user_fields = [
                        "_users_id_requester",  # Champ standard pour le demandeur
                        "users_id",              # Champ standard pour l'affectataire
                        "requester_id",          # Autre variante
                        "assigned_to",           # Champ pour l'affectation
                        "technician_id",         # Champ personnalisé possible
                        "user_id"                # Champ générique
                    ]

                    if field in user_fields and isinstance(value, str) and not value.isdigit():
                        user_id = get_user_id_by_name(value)
                        if user_id is not None:
                            filter_item = [field, op, user_id]
                        else:
                            # Option 1: Ignorer le filtre (silencieux)
                            # continue

                            # Option 2: Retourner une erreur explicite (recommandé)
                            return {
                                "error": f"Utilisateur '{value}' non trouvé dans GLPI. "
                                       f"Vérifiez l'orthographe ou ajoutez-le dans GLPI."
                            }

                    final_filters.append(filter_item)
                else:
                    final_filters.append(filter_item)

            glpi_query["filters"] = final_filters

        # Étape 6: Vérifier la requête
        if glpi_query.get("endpoint") is None:
            return {"error": glpi_query.get("error", "Question non prise en charge")}

        # Étape 7: Obtenir un token GLPI
        try:
            session_token = get_glpi_session_token()
        except Exception as e:
            return {"error": f"Erreur d'authentification GLPI: {str(e)}"}

        # Étape 8: Construire la requête GLPI
        endpoint = glpi_query["endpoint"]
        filters = glpi_query.get("filters", [])
        method = glpi_query.get("method", "GET").upper()
        count_requested = glpi_query.get("count", False)
        limit = glpi_query.get("limit", limit)

        headers = {
            "App-Token": GLPI_APP_TOKEN,
            "Session-Token": session_token,
            "Content-Type": "application/json"
        }

        # Utiliser params pour GET (requests encode automatiquement)
        params = {}
        if filters:
            params["filter"] = filters
        if limit and method == "GET":
            params["limit"] = limit

        url = f"{GLPI_API_URL}{endpoint}"

        # Étape 9: Appeler GLPI
        if method == "GET":
            response = requests.get(url, headers=headers, params=params, timeout=10)
        elif method == "POST":
            data = glpi_query.get("data", None)
            response = requests.post(url, headers=headers, json=data, timeout=10)
        else:
            return {"error": f"Méthode non supportée: {method}"}

        # Étape 10: Traiter la réponse
        if response.status_code in (200, 201, 206):
            try:
                glpi_data = response.json()
            except ValueError:
                return {"error": f"Réponse GLPI invalide: {response.text[:200]}"}

            if count_requested:
                count = len(glpi_data) if isinstance(glpi_data, list) else 1
                return {
                    "mistral_query": glpi_query,
                    "count": count,
                    "glpi_response": f"Il y a {count} tickets correspondant à votre requête."
                }
            else:
                return {"mistral_query": glpi_query, "glpi_response": glpi_data}
        else:
            return {
                "error": f"Erreur GLPI ({response.status_code}): {response.text[:200]}"
            }

    except Exception as e:
        return {"error": f"Erreur inattendue: {str(e)}"}
        
def get_user_id_by_name(name):
    """
    Cherche l'ID d'un utilisateur GLPI par son nom complet.
    Retourne l'ID ou None si non trouvé.
    """
    try:
        session_token = get_glpi_session_token()
        headers = {
            "App-Token": GLPI_APP_TOKEN,
            "Session-Token": session_token,
            "Content-Type": "application/json"
        }

        # Chercher l'utilisateur par son nom
        params = {
            "filter": json.dumps([["name", "=", name]]),
            "limit": 1
        }
        response = requests.get(
            f"{GLPI_API_URL}/User",
            headers=headers,
            params=params,
            timeout=10
        )

        if response.status_code == 200:
            users = response.json()
            if users:
                return users[0]["id"]  # Retourne l'ID du premier utilisateur trouvé
    except Exception as e:
        print(f"[ERROR] Recherche utilisateur: {str(e)}")
    return None


# ========== ROUTES ==========
@app.route("/")
def index():
    return render_template("index.html")

@app.route("/ask", methods=["POST"])
def ask():
    try:
        data = request.json
        question = data.get("question", "")
        model = data.get("model", MISTRAL_MODEL)
        limit = int(data.get("limit", 10))
        result = ask_glpi(question, model, limit)
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ========== DÉMARRAGE ==========
if __name__ == "__main__":
    print("Démarrage du chatbot GLPI - Adapei 42")
    try:
        update_glpi_data()
    except Exception as e:
        print(f"[WARNING] Données GLPI: {str(e)}")
    print("Serveur démarré sur http://localhost:5000")
    app.run(host="0.0.0.0", port=5000, debug=True)