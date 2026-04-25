# StaffHub — Technical Documentation

## 1. Architectural Overview

StaffHub uses a **Hybrid Microservices Architecture**:
- **Main Platform**: Next.js (TypeScript) for the frontend and business logic (Server Actions).
- **Data Layer**: Supabase (PostgreSQL, Auth, Storage).
- **Intelligence Layer**: FastAPI (Python) specialized in RAG-based document retrieval.

## 2. Role-Based Access Control (RBAC)

The system enforces three primary roles:
1. **Admin**: Full access to all modules, including user management and system settings.
2. **HR Partner**: Can source candidates and track their placement progress.
3. **Client**: Can view pre-screened, anonymized talent pool and post new staffing requirements.

## 3. Data Anonymization (PY Standard)

To protect candidate privacy during the initial screening phase, clients only see anonymized profiles.
- **ID Format**: `PY` followed by a 4-digit serial (e.g., `PY0001`).
- **Logic**: Automatically generated during candidate creation or derived from the primary key.
- **Persistence**: Stable across sessions to ensure consistent tracking.

## 4. Candidate Management Lifecycle

### Sourcing
- Candidates are added via the `/candidates` module.
- Includes personal details, experience start dates, skills, and document uploads.

### Matching Engine
- **Logic Location**: `src/lib/actions/matching.ts`.
- **Trigger**: Runs every time a candidate is updated or a new requirement is posted.
- **Criteria**: Matches based on `exp_level`, `skills`, and `job_status`.

### Tagging (Client Tag)
- Admins can manually tag selected candidates to specific client requirements.
- This creates an entry in the `engagements` table with status `Matched`.

## 5. CPQ Assistant (RAG Pipeline)

The AI assistant uses a state-of-the-art RAG pipeline:
1. **Ingestion**: `rag-backend/ingest.py` parses PDFs and creates embeddings using `HuggingFace`.
2. **Retrieval**: Uses hybrid search (Semantic + Keyword) via Qdrant.
3. **Reranking**: `rag-backend/src/reranking/llm_reranker.py` ensures the most relevant context is sent to the LLM.
4. **Streaming**: Next.js streams the AI response to the UI for a "real-time" feel.

## 6. Database Schema

### Profiles
- `id`: UUID (Primary Key)
- `full_name`: Text
- `role`: Enum (admin, hr_partner, client)

### Candidates
- `id`: UUID
- `staff_id`: Text (anonymized ID)
- `screening_score`: Integer (0-100)
- `job_status`: Text (open to work, interviewed, etc.)
- `exp_level`: Text (junior 0yr, mid 3yr, etc.)

### Requirements
- `id`: UUID
- `client_id`: UUID (Reference to Profiles)
- `title`: Text
- `priority`: Text (Normal, High, Critical)

## 7. Security Policies (RLS)

Every table has Row Level Security enabled.
- **Candidates**: Partners can only see candidates they sourced. Admins see all. Clients see anonymized fields.
- **Engagements**: Clients can only see engagements linked to their `client_id`.

## 8. Frontend Conventions

- **State Management**: React `useState` and `useEffect` for local UI state.
- **Data Fetching**: Server Actions for mutation and initial page loads.
- **UI System**: Tailwind CSS with "Midnight" variables (`globals.css`).
- **Icons**: Lucide React for consistent visual language.

---
Last Updated: March 2026
