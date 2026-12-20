"""AWS Graviton desktop identity and start-only power control."""

import json
import re
import time
from dataclasses import dataclass
from http.client import HTTPConnection

from broker.assignment import Assignment


def check_location(account, region):
    if not re.fullmatch(r"[0-9]{12}", account) or not re.fullmatch(
        r"[a-z]{2}-[a-z]+-[0-9]+", region
    ):
        raise ValueError("Expected a 12-digit account and standard AWS region")


def identity():
    # Use only link-local IMDSv2. No proxies, redirects or instance credentials.
    conn = HTTPConnection("169.254.169.254", timeout=3)
    try:
        conn.request(
            "PUT", "/latest/api/token", headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"}
        )
        reply = conn.getresponse()
        if reply.status != 200:
            raise RuntimeError("IMDSv2 token unavailable")
        token = reply.read().decode("ascii")
        conn.request(
            "GET",
            "/latest/dynamic/instance-identity/document",
            headers={"X-aws-ec2-metadata-token": token},
        )
        reply = conn.getresponse()
        if reply.status != 200:
            raise RuntimeError("EC2 identity unavailable")
        return json.loads(reply.read())
    finally:
        conn.close()


@dataclass(frozen=True)
class EC2Desktop(Assignment):
    account: str
    region: str
    instance_id: str
    image_id: str
    provider = "ec2"

    @property
    def identifiers(self):
        return ((self.account, self.region, self.instance_id),)

    def __post_init__(self):
        super().__post_init__()
        check_location(self.account, self.region)
        if not re.fullmatch(r"i-[a-f0-9]{17}", self.instance_id) or not re.fullmatch(
            r"ami-[a-f0-9]{17}", self.image_id
        ):
            raise ValueError("Expected EC2 instance and AMI IDs")

    def verify_local(self):
        doc = identity()
        if (
            doc["accountId"],
            doc["region"],
            doc["instanceId"],
            doc["imageId"],
            doc["architecture"],
        ) != (self.account, self.region, self.instance_id, self.image_id, "arm64"):
            raise ValueError("Run on the matching assigned EC2 instance")


def client(region, service="ec2"):
    # Only the EC2 administrator and a broker with EC2 assignments need boto3.
    import boto3
    from botocore.config import Config

    return boto3.client(
        service,
        region_name=region,
        config=Config(
            connect_timeout=3, read_timeout=5, retries={"total_max_attempts": 2, "mode": "standard"}
        ),
    )


def call(operation, **params):
    from botocore.exceptions import BotoCoreError, ClientError

    try:
        return operation(**params)
    except (ClientError, BotoCoreError) as exc:
        # Keep SDK errors, including request metadata, out of HTTP responses.
        code = exc.response["Error"]["Code"] if isinstance(exc, ClientError) else type(exc).__name__
        raise RuntimeError(f"AWS request failed ({code})") from None


def inspect(api, account, instance_id):
    if not re.fullmatch(r"i-[a-f0-9]{17}", instance_id):
        raise ValueError("Invalid instance ID")
    result = call(api.describe_instances, InstanceIds=[instance_id])
    (reservation,) = result["Reservations"]
    (vm,) = reservation["Instances"]
    tags = {tag["Key"]: tag["Value"] for tag in vm.get("Tags", [])}
    if (
        reservation["OwnerId"] != account
        or vm["InstanceId"] != instance_id
        or vm["Architecture"] != "arm64"
        or vm["RootDeviceType"] != "ebs"
        or tags.get("DesktopOnDemand") != "managed"
        or vm.get("IamInstanceProfile")
        or vm.get("PublicIpAddress")
        or vm["MetadataOptions"]["HttpTokens"] != "required"
        or vm["MetadataOptions"]["HttpEndpoint"] != "enabled"
    ):
        raise ValueError("Unexpected EC2 owner, identity or desktop configuration")
    for nic in vm["NetworkInterfaces"]:
        if (
            nic.get("Association")
            or nic.get("Ipv6Addresses")
            or nic.get("Ipv6Prefixes")
            or any(a.get("Association") for a in nic.get("PrivateIpAddresses", []))
        ):
            raise ValueError("Expected a private IPv4 desktop")
    return vm


def bind(args):
    check_location(args.account, args.region)
    vm = inspect(client(args.region), args.account, args.instance_id)
    if vm["State"]["Name"] != "running":
        raise ValueError("Commission a running EC2 instance before binding")
    return EC2Desktop(
        args.email,
        args.desktop_host,
        args.peer,
        args.proxy,
        args.account,
        args.region,
        args.instance_id,
        vm["ImageId"],
    )


class EC2:
    def __init__(self, clients):
        self.clients = clients
        self.starts = {}

    @classmethod
    def configured(cls, desks):
        regions = {desk.region for desk in desks if desk.provider == "ec2"}
        return cls({region: client(region) for region in regions})

    def ready(self, desk, wake):
        api = self.clients[desk.region]
        vm = inspect(api, desk.account, desk.instance_id)
        if vm["ImageId"] != desk.image_id:
            raise ValueError("Assigned AMI changed")
        state = vm["State"]["Name"]
        key = (desk.region, desk.instance_id)
        if state == "running":
            self.starts.pop(key, None)
            # The browser still has to reach the assigned guest's /open/ready.
            return True
        if state == "pending":
            return False
        if state != "stopped":
            raise RuntimeError("Desktop cannot be started in its current state")
        # A second tab can still see stopped immediately after a successful start.
        if wake and time.monotonic() >= self.starts.get(key, 0):
            response = call(api.start_instances, InstanceIds=[desk.instance_id])
            (change,) = response["StartingInstances"]
            if change["InstanceId"] != desk.instance_id or change["CurrentState"]["Name"] not in (
                "pending",
                "running",
            ):
                raise RuntimeError("Unexpected EC2 start result")
            self.starts[key] = time.monotonic() + 180
        return False
