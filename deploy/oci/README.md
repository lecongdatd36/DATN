# OCI Always Free deployment trial

This deployment uses one Oracle Cloud Infrastructure (OCI) VM and keeps the
existing SQL Server database on SmarterASP.NET. OCI Always Free compute is
best-effort: Oracle may reclaim an idle VM, and free-shape capacity may be
unavailable in the selected home region.

## 1. Create the OCI VM

- Choose Ubuntu and the AMD `VM.Standard.E2.1.Micro` Always Free shape.
- Attach a public IP and create a public subnet.
- Allow inbound TCP 22 only from your admin IP, and TCP 80/443 for web traffic
  in the OCI network security list. Do not expose port 8000.
- Add `cloud-init.yaml` as instance user data to install Docker and prepare
  `/opt/qlnh` and `/etc/qlnh`.
- Point a domain's DNS A record to the VM public IP before starting Caddy;
  Caddy obtains and renews HTTPS certificates automatically.

The E2.1.Micro has 1 GB RAM and a fractional CPU allocation. This Compose
configuration limits Gunicorn to one worker to fit the free shape.

## 2. Install the application configuration

Clone this branch into `/opt/qlnh`:

```sh
sudo -u ubuntu git clone --single-branch --branch deploy/oci-always-free-20261222 \
  https://github.com/lecongdatd36/DATN.git /opt/qlnh
```

If the GitHub repository is private, authenticate on the VM using your normal
secure Git credential flow. Do not put an access token in the clone URL.

Create `/etc/qlnh/qlnh.env` from `.env.example`, set the real domain and SQL
Server values, and protect it:

```sh
sudo install -o ubuntu -g ubuntu -m 0600 \
  /opt/qlnh/deploy/oci/.env.example /etc/qlnh/qlnh.env
sudo -u ubuntu nano /etc/qlnh/qlnh.env
```

Generate a new `SECRET_KEY` with `openssl rand -base64 48`. Never commit or
send the environment file; it contains the Django secret and SQL Server
password.

## 3. Deploy

From `/opt/qlnh`, run:

```sh
bash deploy/oci/deploy.sh
```

The script builds the production image, checks Django and SQL connectivity,
applies pending migrations, creates the shared chatbot cache table, and starts
the app behind Caddy. Confirm the database backup is current before deploying;
the migration step changes the existing SQL Server schema if unapplied
migrations are present.

After DNS has propagated, verify the HTTPS site, login, booking, POS, static
assets, and payment callbacks. Update `ZALOPAY_CALLBACK_URL` in the protected
environment file if online payment callbacks are enabled.

## Limitations

- This is a self-managed VM, not a managed PaaS. The operator owns updates,
  firewall rules, backups, logs, and incident response.
- OCI may reclaim Always Free instances that remain below its CPU/network
  utilization thresholds for seven days. It is not a production availability
  guarantee.
- The repository's `Dockerfile` is used here with Gunicorn via `start.sh`; do
  not run Django's development server in production.
