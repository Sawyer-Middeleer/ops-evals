# Data Residency & Data Processing Addendum (Approved Policy)

- **Hosting Regions:** Production customer workspaces are hosted exclusively in **AWS us-east-1 (Virginia)** for US contracts and **AWS eu-central-1 (Frankfurt)** for EU residency addenda.
- **Cross-Border Transfers:** EU personal data transfers rely on the **EU Standard Contractual Clauses (2021 SCCs)**.
- **Subprocessors:** Approved production subprocessors are **Amazon Web Services (AWS)**, **Cloudflare**, and **Datadog** (observability logs only, scrubbed of customer payload fields).
- **Data Retention & Deletion:** Customer operational telemetry is retained for **12 months** by default and permanently purged within **30 calendar days** of written termination request.
