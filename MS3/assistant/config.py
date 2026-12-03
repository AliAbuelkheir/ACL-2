"""Settings from MS3/.env (Neo4j and Groq). The .env file is ignored by git."""
import os
from pathlib import Path

from dotenv import load_dotenv

MS3_DIR = Path(__file__).resolve().parents[1]
load_dotenv(MS3_DIR / '.env')

NEO4J_URI = os.getenv('NEO4J_URI', 'neo4j://localhost:7687')
NEO4J_USERNAME = os.getenv('NEO4J_USERNAME', 'neo4j')
NEO4J_PASSWORD = os.getenv('NEO4J_PASSWORD', '')
NEO4J_DATABASE = os.getenv('NEO4J_DATABASE') or None   # None = the server's default database
GROQ_API_KEY = os.getenv('GROQ_API_KEY', '')
