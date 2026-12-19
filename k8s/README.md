# Kubernetes Reference Manifests (Optional EKS Target)

These manifests provide an **optional Kubernetes / Amazon EKS (`ap-southeast-1`)** deployment blueprint for the `app-builder-agents` platform, complementing the primary **Amazon ECS Fargate** Terraform stack under [`../terraform/`](../terraform/).

> **Reference only:** Do not apply directly with placeholder values (`111122223333`, `REPLACE_USER_POOL_ID`, `REPLACE_WEB_CLIENT_ID`). Zero secrets are stored in git.

## Files

| File | Purpose |
| :--- | :--- |
| `namespace.yaml` | `aba-platform` namespace enforcing `restricted` Pod Security Standard |
| `configmap.yaml` | IdP-agnostic OIDC config (Cognito, Entra ID, or Keycloak) and Bedrock provider |
| `platform-api.yaml` | IRSA `ServiceAccount`, non-root read-only `Deployment` (2 replicas), and `ClusterIP` Service |
| `platform-ui.yaml` | Non-root read-only Streamlit UI `Deployment` (2 replicas) and `ClusterIP` Service |
| `networkpolicy.yaml` | Default-deny policy with explicit UI→API, DNS, and HTTPS egress rules |
| `ingress.yaml` | Internal AWS ALB Ingress template with TLS 1.3 security policy |
| `kustomization.yaml` | Kustomize entrypoint (`kubectl kustomize k8s/`) |

## Prerequisite Secret (External Secrets / AWS Secrets Manager)

Before deploying to a real cluster, provision `aba-runtime-secrets` in the `aba-platform` namespace (for example via External Secrets Operator backed by AWS Secrets Manager) containing:
- `database-url` — PostgreSQL connection string (`postgresql+psycopg://...`)

## Render & Validate Locally

```bash
kubectl kustomize k8s/
kubectl apply --dry-run=client -k k8s/
```
