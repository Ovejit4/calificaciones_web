"""Ayudas de búsqueda compartidas por las pantallas del portal.

Las pantallas de usuarios y corredoras viven en calificaciones/vistas_admin.py.
"""
from unicodedata import combining, normalize


def texto_busqueda(valor):
    return "".join(letra for letra in normalize("NFD", valor.casefold()) if not combining(letra))
