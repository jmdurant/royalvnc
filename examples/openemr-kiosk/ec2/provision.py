"""Administrator-only launch of one private Arm64 kiosk from a prepared AMI."""

import argparse
import re
import sys

from .desktop import call, check_location, client


def plan(api, args):
    (image,) = call(api.describe_images, ImageIds=[args.image_id], Owners=["self"])["Images"]
    if (
        image["ImageId"] != args.image_id
        or image["OwnerId"] != args.account
        or image["Architecture"] != "arm64"
        or image["RootDeviceType"] != "ebs"
        or image["State"] != "available"
        or image["Public"]
        or image["VirtualizationType"] != "hvm"
    ):
        raise ValueError("Expected an available private Arm64 HVM AMI owned by this account")
    (disk,) = image["BlockDeviceMappings"]
    if disk["DeviceName"] != image["RootDeviceName"] or not disk["Ebs"]["Encrypted"]:
        raise ValueError("Use an AMI with only one encrypted EBS root disk")
    (subnet,) = call(api.describe_subnets, SubnetIds=[args.subnet_id])["Subnets"]
    (group,) = call(api.describe_security_groups, GroupIds=[args.group_id])["SecurityGroups"]
    if (
        subnet["State"] != "available"
        or subnet["SubnetId"] != args.subnet_id
        or subnet["MapPublicIpOnLaunch"]
        or subnet["AssignIpv6AddressOnCreation"]
        or subnet.get("Ipv6Native")
        or subnet["VpcId"] != group["VpcId"]
        or group["GroupId"] != args.group_id
        or group["IpPermissions"]
    ):
        raise ValueError("Use a private IPv4 subnet and same-VPC group with no inbound rules")
    tags = [
        {"Key": "DesktopOnDemand", "Value": "managed"},
        {"Key": "Name", "Value": "dod-" + args.name},
    ]
    return {
        "ImageId": args.image_id,
        "InstanceType": args.instance_type,
        "MinCount": 1,
        "MaxCount": 1,
        "ClientToken": args.client_token,
        "KeyName": args.key_name,
        "NetworkInterfaces": [
            {
                "DeviceIndex": 0,
                "SubnetId": args.subnet_id,
                "Groups": [args.group_id],
                "AssociatePublicIpAddress": False,
                "DeleteOnTermination": True,
            }
        ],
        "MetadataOptions": {
            "HttpTokens": "required",
            "HttpEndpoint": "enabled",
            "HttpPutResponseHopLimit": 1,
            "InstanceMetadataTags": "disabled",
        },
        "BlockDeviceMappings": [
            {
                "DeviceName": disk["DeviceName"],
                "Ebs": {"VolumeType": "gp3", "DeleteOnTermination": True},
            }
        ],
        "TagSpecifications": [
            {"ResourceType": kind, "Tags": tags} for kind in ("instance", "volume")
        ],
        "InstanceInitiatedShutdownBehavior": "stop",
        "UserData": "#!/bin/sh\nset -eu\nexec /usr/local/share/dod-kiosk/proxmox/first-boot\n",
    }


def provision(args):
    from botocore.exceptions import ClientError

    check_location(args.account, args.region)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", args.name) or not re.fullmatch(
        r"[a-zA-Z0-9_-]{16,64}", args.client_token
    ):
        raise ValueError("Use a short machine label and a unique, stable 16-64 character token")
    if call(client(args.region, "sts").get_caller_identity)["Account"] != args.account:
        raise ValueError("Unexpected AWS account")
    api = client(args.region)
    request = plan(api, args)
    if not args.apply:
        try:
            api.run_instances(DryRun=True, **request)
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "DryRunOperation":
                print("AWS accepted the permission check. No instance created.")
                return
            raise
        raise RuntimeError("Unexpected EC2 dry-run result")
    (vm,) = call(api.run_instances, **request)["Instances"]
    print(f"Requested {vm['InstanceId']} in {args.region}. Check cloud-init before binding.")


def main():
    from botocore.exceptions import BotoCoreError, ClientError

    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "account",
        "region",
        "image-id",
        "subnet-id",
        "group-id",
        "key-name",
        "name",
        "client-token",
    ):
        parser.add_argument("--" + name, required=True)
    parser.add_argument(
        "--instance-type", choices=["c8g.medium", "c8g.large", "c8g.xlarge"], default="c8g.medium"
    )
    parser.add_argument("--apply", action="store_true", help="Launch one billable VM")
    args = parser.parse_args()
    try:
        provision(args)
    except (RuntimeError, ValueError, ClientError, BotoCoreError, KeyError, TypeError) as exc:
        sys.exit(f"Provisioning failed. Inspect the account before retrying. {exc}")


if __name__ == "__main__":
    main()
