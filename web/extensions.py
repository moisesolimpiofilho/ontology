from neo4j import GraphDatabase
from pymongo import MongoClient

# Variáveis globais que serão inicializadas no app.py
neo4j_driver = None
mongo_client = None

def init_db_clients(app):
    global neo4j_driver, mongo_client
    
    # Neo4j
    neo4j_driver = GraphDatabase.driver(
        app.config['NEO4J_URI'], 
        auth=(app.config['NEO4J_USER'], app.config['NEO4J_PASSWORD'])
    )
    
    # MongoDB
    mongo_client = MongoClient(app.config['MONGO_URI'])