-- ======================================
-- 1. EXTENSIONS & TYPES
-- ======================================

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'user_role') THEN
        CREATE TYPE public.user_role AS ENUM ('admin', 'partner', 'client');
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'job_status_type') THEN
        CREATE TYPE public.job_status_type AS ENUM (
            'open to work',
            'not interested',
            'ready for interview',
            'submitted to client',
            'interviewed',
            'awaiting client feedback',
            'selected',
            'onboarded',
            'rejected',
            'open for other contracts'
        );
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'job_requirement_type') THEN
        CREATE TYPE public.job_requirement_type AS ENUM ('permanent', 'contract');
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'experience_level_type') THEN
        CREATE TYPE public.experience_level_type AS ENUM (
            'junior 0-2 yrs',
            'mid level 2-5',
            'senior 5-8',
            'principal consultant 8+'
        );
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'req_priority') THEN
        CREATE TYPE public.req_priority AS ENUM ('Urgent', 'High Priority', 'Normal');
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'timesheet_status') THEN
        CREATE TYPE public.timesheet_status AS ENUM ('draft', 'pending', 'approved', 'rejected');
    END IF;
END $$;


-- ======================================
-- 2. TABLES
-- ======================================

CREATE TABLE IF NOT EXISTS public.profiles (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email TEXT UNIQUE NOT NULL,
    full_name TEXT,
    role public.user_role NOT NULL DEFAULT 'partner',
    avatar_url TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.candidates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    email TEXT,
    phone_no TEXT,
    linkedin_url TEXT,
    pronouns TEXT,
    headline TEXT,
    about_info TEXT,
    current_job_title TEXT,
    current_company TEXT,
    job_start_date DATE,
    cpq_start_date DATE,
    exp_level public.experience_level_type,
    oracle_cpq_certified BOOLEAN DEFAULT FALSE,
    job_status public.job_status_type DEFAULT 'open to work',
    requirement_type public.job_requirement_type,
    notice_period TEXT DEFAULT 'N/A',
    bill_start_date DATE,
    bill_end_date DATE,
    bill_contract_duration INTEGER,
    override_contract BOOLEAN DEFAULT FALSE,
    billed_clients TEXT,
    screening_score INTEGER DEFAULT 0,
    screened BOOLEAN DEFAULT FALSE,
    candidate_address TEXT,
    total_experience NUMERIC DEFAULT 0.0,
    relevant_experience NUMERIC DEFAULT 0.0,
    experience_years INTEGER DEFAULT 0,
    client_score NUMERIC DEFAULT 0.0,
    sourced_by UUID REFERENCES public.profiles(id),
    activity_count INTEGER DEFAULT 0,
    staff_id TEXT UNIQUE,
    vmid TEXT,
    skills TEXT[] DEFAULT '{}',
    expertise TEXT[] DEFAULT '{}',
    education JSONB DEFAULT '[]',
    additional_info TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.requirements (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT NOT NULL,
    client_id UUID REFERENCES public.profiles(id),
    priority public.req_priority NOT NULL DEFAULT 'Normal',
    budget_range TEXT,
    experience_years INTEGER DEFAULT 0,
    contract_period INTEGER DEFAULT 6,
    location TEXT,
    description TEXT,
    tech_stack TEXT[] NOT NULL DEFAULT '{}',
    status TEXT DEFAULT 'Open',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.engagements (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id UUID REFERENCES public.candidates(id) ON DELETE CASCADE,
    requirement_id UUID REFERENCES public.requirements(id) ON DELETE CASCADE,
    client_id UUID REFERENCES public.profiles(id) ON DELETE CASCADE,
    start_date DATE,
    billing_rate TEXT,
    status TEXT DEFAULT 'Matched',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.timesheet_issues (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    engagement_id UUID REFERENCES public.engagements(id) ON DELETE CASCADE,
    description TEXT NOT NULL,
    status TEXT DEFAULT 'Open',
    severity TEXT DEFAULT 'Medium',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.candidate_financials (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id UUID REFERENCES public.candidates(id) ON DELETE CASCADE,
    bank_details JSONB DEFAULT '{}',
    tax_info JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.invoices (
    id TEXT PRIMARY KEY,
    engagement_id UUID REFERENCES public.engagements(id) ON DELETE CASCADE,
    amount NUMERIC NOT NULL,
    status TEXT DEFAULT 'Pending',
    period TEXT,
    due_date DATE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.candidate_documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id UUID REFERENCES public.candidates(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    storage_path TEXT NOT NULL,
    public_url TEXT,
    file_type TEXT,
    size INTEGER,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.candidate_ratings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id UUID REFERENCES public.candidates(id) ON DELETE CASCADE,
    client_id UUID REFERENCES public.profiles(id) ON DELETE CASCADE,
    rating INTEGER CHECK (rating BETWEEN 1 AND 5),
    comment TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.timesheets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    engagement_id UUID REFERENCES public.engagements(id) ON DELETE CASCADE,
    week_start DATE NOT NULL,
    hours_logged JSONB NOT NULL DEFAULT '{}',
    total_hours NUMERIC(5,2) DEFAULT 0,
    status public.timesheet_status NOT NULL DEFAULT 'draft',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.activity_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_type TEXT NOT NULL,
    description TEXT NOT NULL,
    created_by UUID REFERENCES public.profiles(id),
    created_at TIMESTAMPTZ DEFAULT NOW()
);


-- ======================================
-- ======================================
-- 3. FUNCTIONS & HELPERS (Bypasses RLS)
-- ======================================

-- Check if current user is an admin
CREATE OR REPLACE FUNCTION public.is_admin()
RETURNS BOOLEAN AS $$
BEGIN
    RETURN (SELECT role FROM public.profiles WHERE id = auth.uid()) = 'admin';
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public;

-- Check if a candidate is engaged with a specific client
CREATE OR REPLACE FUNCTION public.check_candidate_client_match(cand_id UUID, user_id UUID)
RETURNS BOOLEAN AS $$
BEGIN
    RETURN EXISTS (
        SELECT 1 FROM public.engagements
        WHERE candidate_id = cand_id
        AND client_id = user_id
    );
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public;

-- Check if a candidate is sourced by a partner
CREATE OR REPLACE FUNCTION public.check_candidate_partner_match(cand_id UUID, user_id UUID)
RETURNS BOOLEAN AS $$
BEGIN
    RETURN EXISTS (
        SELECT 1 FROM public.candidates
        WHERE id = cand_id
        AND sourced_by = user_id
    );
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public;

-- Check if an engagement belongs to a client
CREATE OR REPLACE FUNCTION public.check_engagement_client(eng_id UUID, user_id UUID)
RETURNS BOOLEAN AS $$
BEGIN
    RETURN EXISTS (
        SELECT 1 FROM public.engagements
        WHERE id = eng_id AND client_id = user_id
    );
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public;

-- Check if an engagement belongs to a partner's candidate
CREATE OR REPLACE FUNCTION public.check_engagement_partner(eng_id UUID, user_id UUID)
RETURNS BOOLEAN AS $$
BEGIN
    RETURN EXISTS (
        SELECT 1 FROM public.engagements e
        JOIN public.candidates c ON e.candidate_id = c.id
        WHERE e.id = eng_id AND c.sourced_by = user_id
    );
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public;

-- Get current user role
CREATE OR REPLACE FUNCTION public.get_my_role()
RETURNS public.user_role AS $$
BEGIN
    RETURN (SELECT role FROM public.profiles WHERE id = auth.uid());
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public;

-- GRANT Execute permissions
GRANT EXECUTE ON FUNCTION public.is_admin() TO authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.check_candidate_client_match(UUID, UUID) TO authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.check_candidate_partner_match(UUID, UUID) TO authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.check_engagement_client(UUID, UUID) TO authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.check_engagement_partner(UUID, UUID) TO authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.get_my_role() TO authenticated, service_role;


-- Drop dashboard metrics function first to change return type if needed
DROP FUNCTION IF EXISTS public.get_dashboard_metrics();

CREATE FUNCTION public.get_dashboard_metrics()
RETURNS jsonb AS $$
DECLARE
    active_count INT;
    open_reqs_count INT;
    avg_score NUMERIC;
    total_candidates INT;
    total_revenue_numeric NUMERIC;
BEGIN
    -- Check admin status bypassing RLS
    IF NOT public.is_admin() THEN
        RAISE EXCEPTION 'Unauthorized: Admins only';
    END IF;

    -- Queries inside SECURITY DEFINER bypass RLS
    SELECT count(*) INTO active_count FROM public.engagements WHERE status = 'Active';
    SELECT count(*) INTO open_reqs_count FROM public.requirements WHERE status = 'Open';
    SELECT count(*), COALESCE(avg(screening_score), 0) INTO total_candidates, avg_score FROM public.candidates;
    
    SELECT COALESCE(SUM(
        CASE 
            WHEN billing_rate ~ '[0-9.]*[Ll]' THEN (substring(billing_rate from '[0-9.]*')::numeric * 100000)
            WHEN billing_rate ~ '^[0-9.]*$' THEN billing_rate::numeric
            ELSE 0
        END
    ), 0)
    INTO total_revenue_numeric
    FROM public.engagements 
    WHERE status = 'Active';

    RETURN jsonb_build_object(
        'active_resources', active_count,
        'open_requirements', open_reqs_count,
        'avg_talent_score', round(avg_score, 1),
        'total_candidates', total_candidates,
        'total_revenue', total_revenue_numeric
    );
END;
$$ LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public;

GRANT EXECUTE ON FUNCTION public.get_dashboard_metrics() TO authenticated, service_role;


CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS TRIGGER AS $$
DECLARE
    raw_role TEXT := NEW.raw_user_meta_data->>'role';
    admin_exists BOOLEAN;
    default_role public.user_role;
BEGIN
    -- Check if any admin already exists
    SELECT EXISTS (SELECT 1 FROM public.profiles WHERE role = 'admin') INTO admin_exists;

    default_role := 
        CASE
            WHEN raw_role = 'admin' THEN 
                CASE WHEN admin_exists THEN 'partner'::public.user_role ELSE 'admin'::public.user_role END
            WHEN raw_role IN ('partner', 'client') THEN raw_role::public.user_role
            ELSE 'partner'::public.user_role
        END;

    INSERT INTO public.profiles (id, email, full_name, role)
    VALUES (
        NEW.id,
        NEW.email,
        NEW.raw_user_meta_data->>'full_name',
        default_role
    );

    UPDATE auth.users
    SET raw_user_meta_data =
        COALESCE(raw_user_meta_data, '{}'::jsonb) ||
        jsonb_build_object('role', default_role)
    WHERE id = NEW.id;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public;


DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;

CREATE TRIGGER on_auth_user_created
AFTER INSERT ON auth.users
FOR EACH ROW
EXECUTE PROCEDURE public.handle_new_user();


-- ======================================
-- 4. RLS
-- ======================================

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.candidates ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.requirements ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.engagements ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.candidate_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.candidate_ratings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.timesheets ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.activity_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.timesheet_issues ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.invoices ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.candidate_financials ENABLE ROW LEVEL SECURITY;


-- Profiles Policies
CREATE POLICY "Public profiles are viewable by everyone"
ON public.profiles FOR SELECT USING (true);

CREATE POLICY "Users can update own profile"
ON public.profiles FOR UPDATE USING (auth.uid() = id);


-- Candidates Policies
CREATE POLICY "Admins full access" ON public.candidates FOR ALL USING (public.is_admin());
CREATE POLICY "Partners manage own candidates" ON public.candidates FOR ALL USING (sourced_by = auth.uid());
CREATE POLICY "Clients view matched candidates" ON public.candidates FOR SELECT USING (public.check_candidate_client_match(id, auth.uid()));

-- Candidate Financials Policies
CREATE POLICY "Admins full access financials" ON public.candidate_financials FOR ALL USING (public.is_admin());
CREATE POLICY "Partners manage own candidate financials" ON public.candidate_financials FOR ALL USING (public.check_candidate_partner_match(candidate_id, auth.uid()));

-- Candidate Documents Policies
CREATE POLICY "Admins full access documents" ON public.candidate_documents FOR ALL USING (public.is_admin());
CREATE POLICY "Partners manage own candidate documents" ON public.candidate_documents FOR ALL USING (public.check_candidate_partner_match(candidate_id, auth.uid()));

-- Requirements Policies
CREATE POLICY "Admins manage requirements" ON public.requirements FOR ALL USING (public.is_admin());
CREATE POLICY "Partners view requirements" ON public.requirements FOR SELECT USING (public.get_my_role() = 'partner');
CREATE POLICY "Clients manage own requirements" ON public.requirements FOR ALL USING (client_id = auth.uid());

-- Engagements Policies
CREATE POLICY "Admins full access engagements" ON public.engagements FOR ALL USING (public.is_admin());
CREATE POLICY "Partners manage candidate engagements" ON public.engagements FOR ALL USING (public.check_candidate_partner_match(candidate_id, auth.uid()));
CREATE POLICY "Clients view own engagements" ON public.engagements FOR SELECT USING (client_id = auth.uid());

-- Timesheets Policies
CREATE POLICY "Admins manage timesheets" ON public.timesheets FOR ALL USING (public.is_admin());
CREATE POLICY "Partners manage own timesheets" ON public.timesheets FOR ALL USING (public.check_engagement_partner(engagement_id, auth.uid()));
CREATE POLICY "Clients view own timesheets" ON public.timesheets FOR SELECT USING (public.check_engagement_client(engagement_id, auth.uid()));

-- Invoices & Issues Policies
CREATE POLICY "Admins manage invoices" ON public.invoices FOR ALL USING (public.is_admin());
CREATE POLICY "Clients view invoices" ON public.invoices FOR SELECT USING (public.check_engagement_client(engagement_id, auth.uid()));

-- ======================================
-- 5. PERFORMANCE INDEXES
-- ======================================

CREATE INDEX IF NOT EXISTS idx_candidates_sourced_by ON public.candidates(sourced_by);
CREATE INDEX IF NOT EXISTS idx_requirements_client_id ON public.requirements(client_id);
CREATE INDEX IF NOT EXISTS idx_engagements_candidate_id ON public.engagements(candidate_id);
CREATE INDEX IF NOT EXISTS idx_engagements_client_id ON public.engagements(client_id);
CREATE INDEX IF NOT EXISTS idx_engagements_requirement_id ON public.engagements(requirement_id);
CREATE INDEX IF NOT EXISTS idx_timesheets_engagement_id ON public.timesheets(engagement_id);
CREATE INDEX IF NOT EXISTS idx_invoices_engagement_id ON public.invoices(engagement_id);

-- ======================================
-- 6. AUTO-UPDATE TIMESTAMPS
-- ======================================

CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS update_candidates_updated_at ON public.candidates;
CREATE TRIGGER update_candidates_updated_at
    BEFORE UPDATE ON public.candidates
    FOR EACH ROW
    EXECUTE PROCEDURE update_updated_at_column();

DROP TRIGGER IF EXISTS update_timesheets_updated_at ON public.timesheets;
CREATE TRIGGER update_timesheets_updated_at
    BEFORE UPDATE ON public.timesheets
    FOR EACH ROW
    EXECUTE PROCEDURE update_updated_at_column();