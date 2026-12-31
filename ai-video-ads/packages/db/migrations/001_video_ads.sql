-- Video creatives and ad campaigns. Follows section 2.1 of the specification, with these changes:
--   performance_score holds 10.00 (NUMERIC(3,2) stops at 9.99)
--   a creative belongs to one set of inputs (params_hash), so nothing is rendered twice
--   a creative has a named reviewer, and every tracked event is counted, not only two of them
CREATE TABLE brand_kits (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    brand_name VARCHAR(255) NOT NULL UNIQUE,
    primary_color VARCHAR(7) NOT NULL,
    secondary_color VARCHAR(7) NOT NULL,
    accent_color VARCHAR(7) NOT NULL,
    background_color VARCHAR(7) NOT NULL,
    font_family VARCHAR(100) NOT NULL DEFAULT 'Inter',
    logo_svg_url TEXT NOT NULL,
    fda_disclaimer TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE products (
    sku VARCHAR(100) PRIMARY KEY,
    data JSONB NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE competitor_videos (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_platform VARCHAR(50) NOT NULL CHECK (source_platform IN ('meta_ad_lib', 'youtube_shorts')),
    competitor_name VARCHAR(255) NOT NULL,
    category VARCHAR(100) NOT NULL,
    video_url TEXT NOT NULL UNIQUE,
    transcript TEXT,
    hook_summary TEXT,
    cta_text TEXT,
    duration_seconds NUMERIC(5,2),
    performance_score NUMERIC(4,2) CHECK (performance_score BETWEEN 0 AND 10),
    identified_gaps TEXT[] NOT NULL DEFAULT '{}',
    simulated BOOLEAN NOT NULL DEFAULT FALSE,
    captured_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE video_creatives (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    product_sku VARCHAR(100) NOT NULL REFERENCES products(sku),
    brand_kit_id UUID NOT NULL REFERENCES brand_kits(id),
    aspect_ratio VARCHAR(10) NOT NULL CHECK (aspect_ratio IN ('9:16', '16:9')),
    duration_seconds INT NOT NULL DEFAULT 30,
    params_hash VARCHAR(64) NOT NULL UNIQUE,
    written_by VARCHAR(100) NOT NULL,
    storyboard_json JSONB NOT NULL,
    citations JSONB NOT NULL,
    coa_url TEXT,
    rendered_video_url TEXT,
    thumbnail_url TEXT,
    compliance_status VARCHAR(50) NOT NULL DEFAULT 'pending'
        CHECK (compliance_status IN ('pending', 'approved', 'rejected')),
    compliance_violations TEXT[] NOT NULL DEFAULT '{}',
    reviewed_by VARCHAR(255),
    reviewed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    CHECK (compliance_status <> 'approved' OR reviewed_by IS NOT NULL)
);

CREATE TABLE ad_campaigns (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL,
    platform VARCHAR(50) NOT NULL
        CHECK (platform IN ('meta', 'ctv_roku', 'ctv_firetv', 'ctv_samsung')),
    status VARCHAR(50) NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'active', 'paused', 'completed')),
    daily_budget_cents BIGINT NOT NULL CHECK (daily_budget_cents > 0),
    currency VARCHAR(3) NOT NULL DEFAULT 'USD',
    target_roas NUMERIC(4,2) NOT NULL DEFAULT 2.50,
    external_campaign_id VARCHAR(255),
    external_adset_id VARCHAR(255),
    simulated BOOLEAN NOT NULL DEFAULT TRUE,
    scaled_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE campaign_creatives (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campaign_id UUID NOT NULL REFERENCES ad_campaigns(id) ON DELETE CASCADE,
    creative_id UUID NOT NULL REFERENCES video_creatives(id) ON DELETE CASCADE,
    vast_tag_url TEXT,
    external_ad_id VARCHAR(255),
    active BOOLEAN NOT NULL DEFAULT TRUE,
    impressions BIGINT NOT NULL DEFAULT 0,
    completions BIGINT NOT NULL DEFAULT 0,
    spend_cents BIGINT NOT NULL DEFAULT 0,
    attributed_revenue_cents BIGINT NOT NULL DEFAULT 0,
    current_roas NUMERIC(10,2) GENERATED ALWAYS AS (
        CASE WHEN spend_cents > 0
             THEN ROUND(attributed_revenue_cents::numeric / spend_cents::numeric, 2) ELSE 0 END
    ) STORED,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_campaign_creative UNIQUE (campaign_id, creative_id)
);

CREATE TABLE ad_events (
    campaign_id UUID NOT NULL REFERENCES ad_campaigns(id) ON DELETE CASCADE,
    creative_id UUID NOT NULL REFERENCES video_creatives(id) ON DELETE CASCADE,
    event VARCHAR(30) NOT NULL,
    total BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (campaign_id, creative_id, event)
);

CREATE TABLE optimizer_decisions (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    campaign_id UUID NOT NULL REFERENCES ad_campaigns(id) ON DELETE CASCADE,
    creative_id UUID NOT NULL REFERENCES video_creatives(id) ON DELETE CASCADE,
    action VARCHAR(30) NOT NULL,
    roas NUMERIC(10,2) NOT NULL,
    reason TEXT NOT NULL,
    budget_cents BIGINT NOT NULL,
    decided_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_creatives_sku ON video_creatives(product_sku);
CREATE INDEX idx_campaign_creatives_roas ON campaign_creatives(current_roas);
