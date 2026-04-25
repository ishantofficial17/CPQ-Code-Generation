# StaffHub — Enterprise CPQ Staffing Platform

StaffHub is a specialized platform for matching high-tier talent with Oracle and Salesforce CPQ (Configure, Price, Quote) staffing requirements. It features an AI-powered CPQ Assistant, real-time candidate matching, and automated documentation management.

## 🚀 Key Features

- **AI-Powered CPQ Assistant**: Specialized chatbot for Oracle CPQ (BML, Commerce) using RAG (Retrieval-Augmented Generation).
- **Intelligent Matching**: Automated candidate-to-requirement matching based on experience and tech stack.
- **Role-Based Access (RBAC)**: Distinct interfaces for Admins, HR Partners, and Clients.
- **Candidate Management**: Full lifecycle tracking, from sourcing to onboarding.
- **Client Management**: Dedicated portal for clients to manage requirements and view pre-screened talent.
- **Document Management**: Secure storage and instant preview for candidate CVs and certifications.

## 🛠️ Tech Stack

### Frontend (Next.js)
- **Framework**: Next.js 15 (App Router)
- **Styling**: Tailwind CSS (Midnight Design System)
- **Icons**: Lucide React
- **Data Export**: XLSX (Excel generation)

### Backend & Database (Supabase)
- **Database**: PostgreSQL with Row Level Security (RLS)
- **Auth**: Supabase Auth (JWT-based session management)
- **Storage**: Supabase Storage for binary document management
- **Functions**: Edge Functions / Server Actions for business logic

### AI/RAG Service (Python)
- **Server**: FastAPI
- **LLM**: Groq (Llama 3 / Mixtral)
- **Vector Store**: Qdrant
- **Framework**: LangChain

## 📁 Folder Structure

```text
├── rag-backend/          # Python RAG service
│   ├── src/              # Retrieval, Reranking, and Memory logic
│   ├── data/             # Source PDFs for indexing
│   └── app.py            # FastAPI server
├── src/
│   ├── app/              # Next.js App Router (Authenticated & Public)
│   ├── components/       # Reusable UI Components
│   ├── lib/              # Shared utilities and Server Actions
│   │   ├── actions/      # Business logic (Candidates, Clients, Matching)
│   │   └── supabase/     # Supabase Client configuration
│   ├── types/            # Centralized TypeScript interfaces
│   └── middleware.ts     # Auth protection and session handling
├── scripts/              # Utility scripts for seeding and maintenance
└── public/               # Static assets
```

## 🏁 Getting Started

### 1. Frontend Setup
```bash
npm install
cp .env.example .env.local
# Fill in your Supabase credentials
npm run dev
```

### 2. AI Backend Setup
```bash
cd rag-backend
python -m venv venv
source venv/bin/scripts/activate  # or venv\Scripts\activate on Windows
pip install -r requirements.txt
python ingest.py  # Index the documents
python app.py     # Start the AI server
```

## 📄 Documentation

For detailed technical architecture, database schema, and security policies, refer to [TECHNICAL.md](./TECHNICAL.md).

## 🛡️ Security

- **RLS**: Every table in Supabase has active Row Level Security.
- **Auth Middleware**: All routes under `(authenticated)` are protected via server-side middleware.
- **Privacy**: Clients only see anonymized candidate data (e.g., PY0001) until a match is confirmed.

---
© 2026 StaffHub Talent Platform. All rights reserved.
