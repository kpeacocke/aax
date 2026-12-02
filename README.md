# AAX – Ansible Automation Platform Alternative

[![CI](https://github.com/kpeacocke/AAX/actions/workflows/ci.yml/badge.svg)](https://github.com/kpeacocke/AAX/actions/workflows/ci.yml)
[![Release](https://github.com/kpeacocke/AAX/actions/workflows/release.yml/badge.svg)](https://github.com/kpeacocke/AAX/actions/workflows/release.yml)

> **Note:** This project is maintained independently. While the author current works at Red Hat, AAX is not an official Red Hat project, product, or service. For production use, Red Hat recommends their commercial [Ansible Automation Platform](https://www.ansible.com/products/automation-platform). And so does the author.

A containerised, open-source alternative to Red Hat Ansible Automation Platform, built from upstream projects and run with Docker Compose. Where practical, AAX uses official upstream runtime images and keeps project-specific customization at the Compose/settings layer.

The project now uses a single, flattened [docker-compose.yml](docker-compose.yml) for all services, with Compose profiles for the controller, hub, and EDA stacks.

## Why AAX

- Full control over your automation stack
- Built from upstream components you can inspect and customise
- Great for development, testing, learning, and self-supported production
- Gateway to AAP. Which is where you should be. *Cough*

## What You Get

AAX delivers the core AAP building blocks using upstream projects:

- **Automation controller:** AWX
- **Private automation hub:** Galaxy NG + Pulp
- **Execution environments:** ee-base, ee-builder, dev-tools
- **Event-driven automation:** ansible-rulebook
- **Automation mesh:** Receptor

For a strict AAP-to-AAX component mapping, implementation status, and gap analysis, see [COMPONENTS.md](COMPONENTS.md).

## Quick Start

```bash
git clone https://github.com/kpeacocke/AAX.git
cd AAX
cp .env.example .env

docker compose --profile controller up -d
```

- **AWX UI:** <http://localhost:18080>
- **Admin password:**

  ```bash
  docker compose --profile controller logs awx-web | grep "Admin password"
  ```

To run the hub stack:

```bash
docker compose --profile hub up -d
```

Profile note:

- If `COMPOSE_PROFILES` is set in `.env`, Docker Compose combines it with any CLI `--profile` flags.
- To run a single stack predictably (for example hub-only), keep `COMPOSE_PROFILES` empty and pass explicit `--profile` flags in the command.

## Local Setup and Validation

For local development and repo validation, use the repo-managed Python environment rather than the system Python. These commands are for developers and CI, not for Portainer itself.

```bash
make bootstrap
make test
```

This creates the local `.venv` environment, installs the repo’s Python tooling, and runs the policy/docs checks used by CI.

## Portainer Deployment Model

This repo is designed to be deployed through Portainer using the Git repository stack workflow.

- Portainer reads the repo as a stack source
- Portainer uses the Compose file and environment variables
- GitHub Actions can trigger a Portainer webhook on main-branch changes
- `make` is local developer tooling only; Portainer does not run `make`

### Modern AAP-like stack strategy

The project intentionally follows a modern, compatible AAP-like model:

- upstream AWX and related components remain the runtime foundation
- the repo owns the compatibility layer: networking, security defaults, env wiring, and integration glue
- custom execution environment and gateway images are built here for the stack
- the repo aims to keep the stack aligned to a recent, tested upstream baseline instead of drifting onto a stale or loosely maintained state

This gives you a recent, practical AAP-like deployment stack without reimplementing the upstream project itself.

See [docs/MODERN_STACK_STRATEGY.md](docs/MODERN_STACK_STRATEGY.md) for the full stack model and release posture.
See [docs/MODERN_STACK_BUILD_PLAN.md](docs/MODERN_STACK_BUILD_PLAN.md) for the concrete upstream component mapping and build plan.
See [docs/PORTAINER_DEVEL.md](docs/PORTAINER_DEVEL.md) for deploying the GitHub-built devel bundle from GHCR.

### Portainer workflow

Use the repo in Portainer like this:

1. Add the repository URL in Portainer as a Git stack source.
2. Set the compose file path to `docker-compose.yml`.
3. Set the environment variables from `.env.example` into the stack environment.
4. Keep `COMPOSE_PROFILES` empty unless you intentionally want a specific stack profile.
5. Use the stack to pull and redeploy after changes.
6. Optionally trigger a redeploy via the webhook from `.github/workflows/deploy.yml`.

This repo is intentionally a Portainer-first deployment repo. The local `make` targets exist only for developer setup and validation.

## Common Commands

```bash
# Local developer bootstrap and validation
make bootstrap
make test

# Local stack operations for a developer workstation
# Build images
docker compose --profile controller --profile hub build

# View status
docker compose ps

# Tail logs
docker compose logs -f

# Stop everything
docker compose down
```

Controller note:

- `awx-web` and `awx-task` default to the official `quay.io/ansible/awx:devel` image.
- If you switch from an older custom AWX image, redeploy so the controller services pull the official image.
- Public AWX traffic should terminate at the gateway on `GATEWAY_PORT`; `AWX_WEB_PORT` remains useful for local direct validation.

Receptor mesh note:

- The Docker Compose receptor mesh connects `awx-receptor` directly to `receptor-execution`, bypassing the `receptor-hop` service. This avoids an unnecessary version-sensitive hop on a single-host deployment where all containers share the same Docker network.
- The Kubernetes manifests retain the three-node mesh (controller → hop → execution) for multi-zone deployments where network segmentation matters.
- The bundled AWX execution image includes the Python libssh binding for `ansible.netcommon` network connections. Individual devices and transports still require separate qualification.

## Portainer Deployment (Synology/NAS)

Use Portainer Git repository stack mode with the single compose file.

1. Stack source:

- Repository URL: your AAX fork/repo
- Compose path: docker-compose.yml

1. Required Portainer environment variables (minimum):

- COMPOSE_PROFILES=controller,hub
- HOST_BIND=127.0.0.1
- AAX_VERSION=latest
- AWX_VERSION=devel
- AWX_EE_VERSION=devel
- RECEPTOR_VERSION=devel
- AWX_POSTGRES_VERSION=15
- HUB_POSTGRES_VERSION=16-alpine
- EDA_POSTGRES_VERSION=15
- AWX_REDIS_VERSION=7.4
- HUB_REDIS_VERSION=7.4-alpine
- EDA_REDIS_VERSION=7.4
- DATABASE_PASSWORD=your-awx-db-password
- SECRET_KEY=your-awx-secret-key
- AWX_ADMIN_PASSWORD=your-awx-admin-password
- HUB_DB_PASSWORD=your-hub-db-password
- HUB_ADMIN_PASSWORD=your-hub-admin-password
- GALAXY_SECRET_KEY=your-galaxy-secret-key
- PULP_SECRET_KEY=your-pulp-secret-key

To enable EDA, add `eda` to `COMPOSE_PROFILES`, set `EDA_DB_PASSWORD`, and
configure `EDA_CONTROLLER_URL`, `EDA_WEBSOCKET_BASE_URL`, and
`EDA_PODMAN_DNS` for your hostname/network. EDA activation services and their
interactive bootstrap procedure are documented in
[images/eda-server/README.md](images/eda-server/README.md).

1. Synology reverse proxy hostnames (recommended):

- ALLOWED_HOSTS=awx.example.com,hub.example.com,localhost,127.0.0.1
- AWX_CSRF_TRUSTED_ORIGINS=<https://awx.example.com,https://hub.example.com>
- GALAXY_ALLOWED_HOSTS=hub.example.com,galaxy-ng,gateway,localhost,127.0.0.1
- PULP_ALLOWED_HOSTS=awx.example.com,hub.example.com,localhost,127.0.0.1,[::1],pulp-api,pulp-content,galaxy-ng,gateway
- PULP_CONTENT_ORIGIN=<https://awx.example.com>
- PULP_ANSIBLE_API_HOSTNAME=<https://hub.example.com>

1. Synology DSM Login Portal reverse proxy rules:

- Rule 1: <https://awx.example.com> -> <http://127.0.0.1:18088>
- Rule 2: <https://hub.example.com> -> <http://127.0.0.1:15001>

1. Expected public health signals after deployment:

- `https://awx.example.com/api/v2/ping/` returns `200` when controller traffic is correctly routed through the gateway.
- `https://hub.example.com/api/galaxy/` returns `403` before login; this is a healthy unauthenticated hub response.
- Pulp remains gateway-routed under the AWX hostname, for example `https://awx.example.com/pulp/api/v3/` and `https://awx.example.com/pulp/content/`.

1. Certificates in DSM:

- Create or import certificates for awx.example.com and hub.example.com in Control Panel -> Security -> Certificate.
- Assign each certificate to the matching reverse proxy rule.

1. Deploy and monitor:

- Portainer pulls the prebuilt AAX images selected by `AAX_VERSION`.
- After changes, use Update the stack and Re-pull image and redeploy.
- Check container health before testing URLs.

Operational notes:

- Keep COMPOSE_PROFILES empty in .env for local CLI runs, then set profiles explicitly in Portainer variables.
- Do not expose raw Pulp ports on the router.
- Keep HOST_BIND=127.0.0.1 when DSM reverse proxy is on the same NAS.
- After editing stack variables in Portainer, use re-pull and redeploy so stale environment values do not survive the update.
- Keep the `tools` profile disabled during normal operation. Enable it only
  while using `ee-builder` or the interactive developer containers; the builder
  has deliberate Docker socket access.
- PostgreSQL uses upstream major channels (`15` means the newest `15.x` and
  `16-alpine` the newest Alpine-based `16.x`). Redis uses minor channels (`7.4`
  means the newest `7.4.x`). They carry Watchtower's enable and monitor-only
  labels, so an available update is reported but never installed automatically.
  Approve it by updating the Portainer stack with **Re-pull image and redeploy**.
- AWX, AWX EE, and Receptor remain fully pinned. Select their upgrades
  deliberately by changing the matching Portainer version variable. The lab
  deployment follows the tested AAX `latest` main-branch channel; replace
  `AAX_VERSION` with a semantic release tag when an immutable release is
  available.

## Requirements

- Docker Engine 20.10+
- Docker Compose 5.1.0+
- 4 GB RAM and 20 GB disk space
- macOS, Windows (WSL2), or Linux

## Docs and Advanced Topics

- Architecture overview: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Docs index: [docs/INDEX.md](docs/INDEX.md)
- Controller stack details: [controller/CONTROLLER.md](controller/CONTROLLER.md)
- Private hub details: [hub/HUB.md](hub/HUB.md)
- EDA controller and activation runtime: [images/eda-server/README.md](images/eda-server/README.md)
- Kubernetes deployment: [k8s/K8S.md](k8s/K8S.md)
- HA guidance: [docs/HA-DEPLOYMENT.md](docs/HA-DEPLOYMENT.md)
- Testing: [tests/TESTS.md](tests/TESTS.md)
- Home Pi and network operations: [automation/README.md](automation/README.md)

## Security

For security issues, see [SECURITY.md](SECURITY.md).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

This project is licenced under the Apache License 2.0 – see [LICENSE](LICENSE).

## Changelog

See [CHANGELOG.md](CHANGELOG.md) for release history and version information.

## Support

- Issues: <https://github.com/kpeacocke/AAX/issues>
- Discussions: <https://github.com/kpeacocke/AAX/discussions>
- Wiki: <https://github.com/kpeacocke/AAX/wiki>

## Disclaimer

This project is not affiliated with, endorsed by, or sponsored by Red Hat, Inc. or Ansible, Inc. All trademarks are property of their respective owners.
