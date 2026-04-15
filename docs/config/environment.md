# Environment Configuration Contract

All runtime configuration must come from environment variables.

## Publisher

Env files:
- config/publisher.env.local
- config/publisher.env.aws

Required variables:
- ATHENA_DATABASE
- ATHENA_OUTPUT_LOCATION
- ARTIFACT_BUCKET
- ARTIFACT_S3_PREFIX (optional)

## Portal

Env files:
- config/portal.env.local
- config/portal.env.aws

Required variables:
- PORTAL_HOSTED_BUILD
- VITE_ARTIFACT_BASE_URL

Deployment variables:
- PORTAL_WEB_BUCKET
- PORTAL_DEMO_URL
- PORTAL_CLOUDFRONT_DISTRIBUTION_ID (optional)

## Rules

- Never hardcode AWS resources in code
- Always read config from environment variables
- Local mode must work with empty AWS variables
- AWS mode must fail fast if required variables are missing