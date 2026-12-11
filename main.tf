terraform {
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

variable "project_id" {
  type        = string
  description = "Google Cloud project ID for Cloud Run Job, Artifact Registry, Secret Manager, and Discovery Engine."
}

variable "region" {
  type    = string
  default = "us-central1"
}

# 1. Service Account
resource "google_service_account" "clips_bot" {
  account_id   = "daily-press-clips-bot"
  display_name = "Daily Press Clips Bot"
}

# 2. Artifact Registry (To store the container image)
resource "google_artifact_registry_repository" "repo" {
  location      = var.region
  repository_id = "daily-press-clips"
  description   = "Docker repository for press clips script"
  format        = "DOCKER"
}

# 3. Secret Manager - Secrets
resource "google_secret_manager_secret" "gemini_key" {
  secret_id = "GEMINI_API_KEY"
  replication {
    auto {}
  }
}

resource "google_secret_manager_secret" "cf_account" {
  secret_id = "CLOUDFLARE_ACCOUNT_NUMBER"
  replication {
    auto {}
  }
}

resource "google_secret_manager_secret" "cf_key" {
  secret_id = "CLOUDFLARE_BROWSER_RENDERING_API_KEY"
  replication {
    auto {}
  }
}

# 4. IAM - Grant Service Account access to Secrets
resource "google_secret_manager_secret_iam_member" "gemini_access" {
  secret_id = google_secret_manager_secret.gemini_key.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.clips_bot.email}"
}

resource "google_secret_manager_secret_iam_member" "cf_account_access" {
  secret_id = google_secret_manager_secret.cf_account.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.clips_bot.email}"
}

resource "google_secret_manager_secret_iam_member" "cf_key_access" {
  secret_id = google_secret_manager_secret.cf_key.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.clips_bot.email}"
}

# 5. Discovery Engine IAM
resource "google_project_iam_member" "discovery_engine_viewer" {
  project = var.project_id
  role    = "roles/discoveryengine.viewer"
  member  = "serviceAccount:${google_service_account.clips_bot.email}"
}

# 6. Cloud Run Job
resource "google_cloud_run_v2_job" "default" {
  name     = "daily-press-clips"
  location = var.region
  deletion_protection = false

  template {
    template {
      max_retries     = 1
      service_account = google_service_account.clips_bot.email
      containers {
        # Note: Replace this with your actual image path after first build:
        # ${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.repo.name}/daily-press-clips:latest
        image = "us-docker.pkg.dev/cloudrun/container/hello" 

        resources {
          limits = {
            cpu    = "1000m"
            memory = "4Gi"
          }
        }

        env {

          name = "GEMINI_API_KEY"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.gemini_key.secret_id
              version = "latest"
            }
          }
        }
        env {
          name = "CLOUDFLARE_ACCOUNT_NUMBER"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.cf_account.secret_id
              version = "latest"
            }
          }
        }
        env {
          name = "CLOUDFLARE_BROWSER_RENDERING_API_KEY"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.cf_key.secret_id
              version = "latest"
            }
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [
      template[0].template[0].containers[0].image,
    ]
  }
}

# 6. Cloud Scheduler (6 AM Eastern)
resource "google_cloud_scheduler_job" "trigger" {
  name             = "daily-press-clips-trigger"
  description      = "Triggers the press clips Cloud Run Job"
  schedule         = "0 6 * * *"
  time_zone        = "America/New_York"
  attempt_deadline = "320s"
  region           = var.region

  http_target {
    http_method = "POST"
    uri         = "https://${var.region}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${var.project_id}/jobs/${google_cloud_run_v2_job.default.name}:run"

    oauth_token {
      service_account_email = google_service_account.clips_bot.email
    }
  }
}

# 7. IAM - Grant Service Account permission to trigger the Job
resource "google_cloud_run_v2_job_iam_member" "invoker" {
  project  = google_cloud_run_v2_job.default.project
  location = google_cloud_run_v2_job.default.location
  name     = google_cloud_run_v2_job.default.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.clips_bot.email}"
}
