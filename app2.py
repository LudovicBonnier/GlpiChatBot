from flask import Flask, request, jsonify
import requests
import os
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)

# Configuration GLPI
GLPI_API_URL = os.getenv("GLPI_API_URL", "https://support.adapei42.fr/apirest.php")
GLPI_APP_TOKEN = os.getenv("GLPI_APP_TOKEN")
GLPI_USER = os.getenv("GLPI_USER")
GLPI_PASSWORD = os.getenv("GLPI_PASSWORD")

# Variable globale pour le Session-Token
current_session_token = None

def get_glpi_session_token():
    global current_session_token
    if current_session_token:
        return current_session_token

    if not all([GLPI_API_URL, GLPI_APP_TOKEN, GLPI_USER, GLPI_PASSWORD]):
        raise Exception("Variables d'environnement manquantes !")

    headers = {"App-Token": GLPI_APP_TOKEN, "Content-Type": "application/json"}
    data = {"login": GLPI_USER, "password": GLPI_PASSWORD}

    response = requests.post(
        f"{GLPI_API_URL}/initSession",
        headers=headers,
        json=data,
        timeout=10  # ✅ Timeout de 10 secondes
    )
    if response.status_code == 200:
        current_session_token = response.json().get("session_token")
        return current_session_token
    else:
        raise Exception(f"Erreur GLPI: {response.status_code} - {response.text[:200]}")

def ask_glpi(question):
    try:
        session_token = get_glpi_session_token()
    except Exception as e:
        return {"error": str(e)}

    filters = []
    if "ouverts" in question.lower() and "tickets" in question.lower():
        filters.append(["status", "=", "open"])

    headers = {
        "App-Token": GLPI_APP_TOKEN,
        "Session-Token": session_token,
        "Content-Type": "application/json"
    }
    params = {"filter": filters, "limit": 10}  # ✅ Limite à 10 résultats

    try:
        response = requests.get(
            f"{GLPI_API_URL}/Ticket",
            headers=headers,
            params=params,
            timeout=10
        )
        if response.status_code in (200, 206):  # ✅ Accepte 200 et 206
            try:
                tickets = response.json()
                return {
                    "glpi_query": {"filter": filters, "limit": 10},
                    "tickets": tickets
                }
            except ValueError:
                return {"error": f"Réponse GLPI invalide: {response.text[:200]}..."}
        else:
            return {"error": f"Erreur GLPI: {response.status_code} - {response.text[:200]}..."}
    except requests.exceptions.Timeout:
        return {"error": "Timeout: La requête à GLPI a pris trop de temps."}
    except Exception as e:
        return {"error": f"Erreur: {str(e)}"}

@app.route("/ask", methods=["POST"])
def ask():
    data = request.json
    question = data.get("question", "")
    result = ask_glpi(question)
    return jsonify(result)

if __name__ == "__main__":
    print(f"GLPI_API_URL: {GLPI_API_URL}")
    print(f"GLPI_APP_TOKEN: {GLPI_APP_TOKEN[:5]}...")
    app.run(host="0.0.0.0", port=5000, debug=True)