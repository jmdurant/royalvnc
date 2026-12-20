# One broker for EC2 and Proxmox

Run all commands from `examples/openemr-kiosk`. These are lab desktops for synthetic data. The existing [NetBird host and path rules](../proxmox/workspace.md#set-up-the-two-netbird-services) and [guest launcher](../launcher/README.md) apply to both providers. A browser can only request its own preassigned desktop. The administrator provisions and commissions each VM separately.

## Start without AWS

On Debian 13 with `python3-boto3` installed, run the following. The tests use local AWS SDK stubs with dummy credentials and no cloud endpoints. They never launch instances. Proxmox-only installations can run just `test_workspace.py` without boto3.

```sh
python3 -B -m unittest discover -s tests -v
```

On Debian Arm64, we also installed the systemd service with legacy Proxmox assignments, then mixed assignments, then EC2 only. HTTPS requests to a local WireGuard interface returned the expected redirects and denied unknown accounts. The test supplied fixture identities. Live EC2 admission, IAM and guest setup still need a separate test.

## Prepare AWS when available

Use one test account, a private subnet with outbound connectivity to NetBird and the required app endpoints, an empty inbound security group and an existing EC2 key pair. Verify routing, DNS and outbound policy separately. Keep the broker on a dedicated management peer. Give the broker a short-lived credential source available to the `dod-workspace` service account, such as an EC2 instance role on the management host. Leave the desktop without an instance profile. Never put cloud credentials in assignments, cloud-init, browser responses or the desktop image.

Use a private, account-owned Arm64 HVM AMI with cloud-init and one encrypted EBS root volume. Prepare a clean Debian AMI with the [guest packages](../README.md#start-in-the-guest), Selkies, NetBird, `python3-gunicorn`, `polkitd`, a root-owned copy of this example at `/usr/local/share/dod-kiosk` and the [lab release](../README.md#build-the-lab-app) at `/srv/dod-web`. Preserve script executable bits. Leave the kiosk uninstalled, cloud-init ready for a fresh instance, and NetBird unenrolled. Remove builder credentials, machine identity, SSH host keys and session data before imaging. The EC2 user data invokes the same per-instance installation hook as the local template.

Use a separate provisioning identity on the admin machine. It needs access to the selected AMI, networking, key pair, encrypted storage and tags, plus permission to describe those resources and launch an instance. The default command checks the caller account, AMI, subnet, security group and [EC2 launch permissions](https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/ec2/client/run_instances.html). It makes AWS API calls. Replace every sample value.

```sh
python3 -m ec2.provision --account 123456789012 --region us-east-1 \
  --image-id ami-00000000000000001 --subnet-id subnet-00000000000000001 \
  --group-id sg-00000000000000001 --key-name lab-admin \
  --name lab-001 --client-token dod-lab-001-20261220
```

Only add `--apply` for an approved billable launch. The default is one [Graviton c8g.medium](https://docs.aws.amazon.com/ec2/latest/instancetypes/co.html). Use a unique [client token](https://docs.aws.amazon.com/ec2/latest/devguide/ec2-api-idempotency.html) per intended launch and keep it and all parameters stable for retries. Inspect AWS before retrying after any ambiguous failure. A dry run cannot verify boot, capacity or networking.

## Commission and assign

1. Through a private management path, temporarily allow SSH from just the admin source to this guest. Verify cloud-init finished, `/etc/dod-kiosk-ready` exists and the kiosk is stopped. Enroll a unique NetBird peer and set [browser mode, wt0 and the guest certificate](../browser.md#repeat-in-an-isolated-lab). Record the tunnel IP. Keep both application ports private. Remove temporary SSH access after commissioning.
2. On the trusted admin machine, run the following with the exact SSO email. EC2 cannot report the guest's NetBird tunnel IP. Supply the verified address yourself. The tool reads the instance identity and AMI from EC2 and creates a new private JSON file.

```sh
python3 -m broker.assign bind-ec2 /private/lab-001.json \
  --account 123456789012 --region us-east-1 --instance-id i-0123456789abcdef0 \
  --email pilot@example.invalid --desktop-host desk.nb.example.invalid \
  --peer 100.71.1.4 --proxy 100.71.1.2
```

3. Transfer only this assignment to its guest. From the guest's copy of this directory run `sudo python3 -m broker.assign install-guest /root/lab-001.json`. It checks the local [IMDSv2 identity document](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/retrieve-iid.html), address and TLS certificate. The launcher checks the configured tunnel IP again at startup. Keep the same assignment on the broker.
4. Follow the [management installation](../proxmox/workspace.md#install-the-management-service) with `python3-boto3` added. For EC2 only, omit `DOD_PVE_HOST`, `wake.token` and `pve-ca.pem`. Keep `DOD_ENTRY_HOST`, `DOD_ENTRY_PROXY`, the management TLS files and one JSON file per assigned desktop. Run `sudo ./broker/install-workspace` after every assignment change. Legacy Proxmox files without a provider field still work.
5. Adapt [the example broker policy](wake-policy.json) to your own region, account and specific instance ARNs. It grants regional inventory visibility and restricts starts to those IDs with the management tag. Do not grant launch, tagging, stop or terminate privileges to the browser-facing broker. See [AWS's tag-based access example](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_examples_ec2_tag-owner.html).
6. Verify the [full user journey and revocation](../proxmox/workspace.md#test-and-operate). A pending instance returns 202. A running instance still needs an authenticated response from the guest launcher. Wrong identities, unexpected machine state or provider failure block startup. By default the 30-minute kiosk limit and **End session** clear the session while the VM continues running. To allow [guest idle shutdown](../launcher/README.md#optional-idle-shutdown), first confirm the instance uses the `stop` shutdown behavior requested by `provision.py`. Verify a complete stop and wake cycle with synthetic data. Stop or terminate the instance administratively when done and check remaining storage and network charges. Never reuse a commissioned guest for another person.

## Next measurements

Use the [local two- and four-guest results](../tests/media/README.md#concurrent-sessions-on-arm64) as a reference. On EC2, start with two independent desktops and identities. Verify each sees only its own window and input. Measure click to working login, concurrent typing and scrolling, CPU, memory pressure, streaming bandwidth, and media quality during a real test call. End one session and verify the other continues. Repeat with four if headroom permits. The [guest media probe](../tests/media/README.md) checks the media path separately. These short tests cannot establish production capacity.
