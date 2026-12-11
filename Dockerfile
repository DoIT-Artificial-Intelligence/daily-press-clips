# Use Python 3.12 slim image
FROM python:3.12-slim

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Set working directory
WORKDIR /app

# Copy the source code
COPY . .

# Install ONLY the dependencies required for the press query script
RUN uv pip install --system \
    "google-cloud-discoveryengine" \
    "google-api-python-client" \
    "google-auth" \
    "tzdata"

# Command to run all scripts
CMD ["sh", "-c", "uv run prd/governor_moore_query.py && uv run prd/aruna_miller_query.py && uv run prd/dawn_moore_query.py && uv run prd/maryland_department_of_transportation_query.py && uv run prd/maryland_department_of_health_query.py && uv run prd/maryland_department_of_environment_query.py && uv run prd/maryland_department_of_it_query.py && uv run prd/maryland_department_of_natural_resources_query.py && uv run prd/maryland_department_of_agriculture_query.py && uv run prd/maryland_department_of_state_police_query.py && uv run prd/maryland_state_department_of_education_query.py && uv run prd/maryland_department_of_human_services_query.py && uv run prd/maryland_department_of_commerce_query.py && uv run prd/maryland_department_of_labor_query.py"]
