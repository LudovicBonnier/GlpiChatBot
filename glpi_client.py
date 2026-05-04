import os
import requests
from dotenv import load_dotenv

load_dotenv()

class GLPIClient:
    def __init__(self):
        self.base_url = os.getenv("GLPI_API_URL")
        self.app_token = os.getenv("GLPI_APP_TOKEN")
        self.session_token = os.getenv("GLPI_USER_TOKEN")
        self.headers = {
            "App-Token": self.app_token,
            "Session-Token": self.session_token,
            "Content-Type": "application/json"
        }

    def get_tickets(self, filters=None):
        """Récupère les tickets avec des filtres optionnels."""
        url = f"{self.base_url}/Ticket"
        params = {}
        if filters:
            params["filter"] = filters
        response = requests.get(url, headers=self.headers, params=params)
        response.raise_for_status()
        return response.json()

    def get_ticket(self, ticket_id):
        """Récupère un ticket spécifique."""
        url = f"{self.base_url}/Ticket/{ticket_id}"
        response = requests.get(url, headers=self.headers)
        response.raise_for_status()
        return response.json()

    def create_ticket(self, data):
        """Crée un nouveau ticket."""
        url = f"{self.base_url}/Ticket"
        response = requests.post(url, headers=self.headers, json=data)
        response.raise_for_status()
        return response.json()