# Technology Stack

## Overview

This document records the technologies actively used in NIVAAS and the role each technology plays within the platform.

NIVAAS is built as a full-stack urban intelligence platform combining data engineering, geospatial analytics, recommendation systems, and modern web development.

---

# Technology Summary

| Layer | Technologies |
|---------|---------|
| Frontend | React, TypeScript, TailwindCSS, Vite, React Router, Leaflet |
| Frontend testing | Vitest, Testing Library, jsdom |
| Backend | FastAPI, Python, Pydantic, psycopg 3 |
| Database | PostgreSQL, PostGIS, Supabase |
| Recommendation Engine | Plain Python (weighted scoring and cosine similarity) |
| Conversational layer | Rule-based NLU, parameterised SQL, BM25; optional Gemini or Ollama answer wording and an optional Groq query planner (off by default, `docs/PLANNER.md`), all over `httpx` |
| API Communication | `fetch`, through one typed client (`src/lib/api.ts`) |
| Infrastructure | Docker, Docker Compose |
| Deployment | Vercel, Render, Supabase |
| Version Control | Git, GitHub |

---

# Frontend

## React

Used to build the user interface through reusable components.

Responsibilities:

- Recommendation workflow
- Locality exploration
- Locality profiles
- Dashboard views

---

## TypeScript

Provides static typing across the frontend codebase.

Benefits:

- Improved maintainability
- Better developer tooling
- Reduced runtime errors

---

## TailwindCSS

Utility-first styling framework used throughout the frontend.

Benefits:

- Rapid UI development
- Consistent styling
- Reduced CSS complexity

---

## Vite

Frontend build tool and development server.

Benefits:

- Fast development startup
- Efficient production builds

---

## React Router

Client-side routing: `/find`, `/explore`, `/compare`, `/locality/:slug`. Page inputs (budget, filters, compared
localities) live in the URL, so results can be shared and survive a refresh. Component state uses React's own hooks;
no global state library is needed.

---

## Leaflet

Map of a locality's reference point with the 1 km and 2 km radii used by the accessibility features, on
OpenStreetMap tiles.

---

## Vitest and Testing Library

Interaction tests for the pages and NivBot with a mocked `fetch`, run by `npm test`.

---

# Backend

## FastAPI

Primary backend framework.

Responsibilities:

- REST APIs
- Request handling
- Recommendation endpoints
- Locality endpoints
- API documentation

---

## Pydantic

Used for:

- Request validation
- Response validation
- Configuration management

---

## Python

Core backend programming language.

Used for:

- API development
- Recommendation engine
- Feature engineering
- Data processing

---

# Database

## PostgreSQL

Primary relational database.

Stores:

- Localities
- Properties
- Listings
- Amenities
- Historical records
- Feature data

---

## PostGIS

Spatial extension for PostgreSQL.

Used for:

- Geospatial calculations
- Distance measurements
- Spatial analysis

---

## Supabase

Managed PostgreSQL platform used in production.

Responsibilities:

- Database hosting
- Managed infrastructure
- Database access

---

# Recommendation Engine

## Plain Python

The engine (`backend/app/services/recommendation_service.py`) is a weighted sum of feature scores plus a small cosine
similarity term. Cosine similarity is a short function rather than a scikit-learn call: scikit-learn's input
validation cost about 0.36 ms per call, most of a request's time. scikit-learn remains a development dependency only,
for a test that checks the two give identical results.

The recommendation engine is based on feature similarity rather than predictive machine learning models.

---

# Infrastructure

## Docker

Provides a reproducible local development environment.

Benefits:

- Consistent setup
- Environment isolation
- Simplified onboarding

---

## Docker Compose

Used to orchestrate local services during development.

---

# Deployment

## Vercel

Hosts the production frontend application.

---

## Render

Hosts the production FastAPI backend.

---

## Supabase

Hosts the production PostgreSQL + PostGIS database.

---

# Version Control

## Git

Source control system used throughout development.

---

## GitHub

Repository hosting, collaboration, and project management.

---

# Design Philosophy

Technology choices in NIVAAS follow several principles:

- Prefer simple solutions over unnecessary complexity.
- Use proven and well-supported tools.
- Keep operational overhead low.
- Prioritize maintainability and readability.
- Select technologies that directly support product requirements.

---

# Current Scope

The current implementation does not use:

- Apache Spark
- Kafka
- Airflow
- Kubernetes
- Redis
- MongoDB
- LangChain
- Vector Databases
- Deep Learning Models

These technologies may be evaluated in future versions if clear engineering requirements emerge.
