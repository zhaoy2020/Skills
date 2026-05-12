import os
from dotenv import load_dotenv


load_dotenv()


OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
EMAIL = os.getenv("EMAIL")

PDF_DIR = "./data/pdfs"
OUTPUT_DIR = "./data/outputs"
CHUNK_DIR = "./data/chunks"