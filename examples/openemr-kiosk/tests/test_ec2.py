"""Exercise the real SDK serializer and response models without a cloud account."""

import io
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock, patch

import boto3
from botocore.stub import Stubber
from test_workspace import CLOUD, ENTRY, PROXY, request

from broker.workspace import Workspace
from ec2.desktop import EC2, bind
from ec2.provision import plan, provision

IDS = {"InstanceIds": [CLOUD.instance_id]}


def sdk(service):
    return boto3.client(
        service,
        region_name=CLOUD.region,
        aws_access_key_id="unused",
        aws_secret_access_key="unused",
        endpoint_url="https://127.0.0.1:1",
    )


def instance(state="stopped", **changes):
    vm = {
        "InstanceId": CLOUD.instance_id,
        "ImageId": CLOUD.image_id,
        "Architecture": "arm64",
        "State": {"Name": state},
        "RootDeviceType": "ebs",
        "Tags": [{"Key": "DesktopOnDemand", "Value": "managed"}],
        "NetworkInterfaces": [{"PrivateIpAddress": "10.0.0.8"}],
        "MetadataOptions": {"HttpTokens": "required", "HttpEndpoint": "enabled"},
    }
    vm.update(changes)
    return vm


class EC2Tests(unittest.TestCase):
    def setUp(self):
        self.api = sdk("ec2")
        self.stub = Stubber(self.api)
        self.stub.activate()
        self.addCleanup(self.stub.deactivate)
        self.addCleanup(self.stub.assert_no_pending_responses)
        self.provider = EC2({CLOUD.region: self.api})
        self.app = Workspace(ENTRY, PROXY, {CLOUD.email: CLOUD}, {"ec2": self.provider})

    def describe(self, state="stopped", owner=CLOUD.account, **changes):
        reservation = {"OwnerId": owner, "Instances": [instance(state, **changes)]}
        self.stub.add_response("describe_instances", {"Reservations": [reservation]}, IDS)

    def test_only_one_start_even_if_reads_are_stale(self):
        self.describe()
        self.assertEqual(request(self.app, CLOUD, "/ready")[0], 202)
        self.describe()
        change = {"InstanceId": CLOUD.instance_id, "CurrentState": {"Name": "pending"}}
        self.stub.add_response("start_instances", {"StartingInstances": [change]}, IDS)
        self.describe()
        self.describe()
        with ThreadPoolExecutor(3) as pool:
            self.assertEqual(
                list(pool.map(lambda _: request(self.app, CLOUD)[0], range(3))), [202, 202, 202]
            )
        self.describe("pending")
        self.assertEqual(request(self.app, CLOUD, "/ready")[0], 202)
        self.describe("running")
        self.assertEqual(request(self.app, CLOUD, "/ready")[0], 204)
        self.describe("running")
        self.assertEqual(request(self.app, CLOUD)[0], 204)

    def test_refuse_mismatched_and_unsafe_instances(self):
        for fields in [
            {"owner": "098765432109"},
            {"Tags": []},
            {"InstanceId": "i-00000000000000002"},
            {"ImageId": "ami-00000000000000002"},
            {"Architecture": "x86_64"},
            {"PublicIpAddress": "192.0.2.1"},
            {"IamInstanceProfile": {"Id": "unexpected"}},
            {"MetadataOptions": {"HttpTokens": "optional"}},
            {"NetworkInterfaces": [{"Ipv6Addresses": [{"Ipv6Address": "2001:db8::1"}]}]},
            {"state": "terminated"},
            {"state": "stopping"},
        ]:
            self.describe(**fields)
            with self.assertRaises((ValueError, RuntimeError), msg=fields):
                self.provider.ready(CLOUD, True)

    def test_access_denied_never_exposes_aws_details(self):
        self.stub.add_client_error(
            "describe_instances", "UnauthorizedOperation", "internal detail", expected_params=IDS
        )
        with self.assertLogs(level="ERROR") as logs:
            code, _, body = request(self.app, CLOUD)
        self.assertEqual((code, body), (503, b""))
        self.assertNotIn("internal detail", str(logs.output))

    def test_binding_requires_running_and_records_image(self):
        args = SimpleNamespace(
            instance_id=CLOUD.instance_id,
            email=CLOUD.email,
            account=CLOUD.account,
            region=CLOUD.region,
            peer=CLOUD.peer,
            proxy=CLOUD.proxy,
            desktop_host=CLOUD.host,
        )
        with patch("ec2.desktop.client", return_value=self.api):
            self.describe()
            with self.assertRaises(ValueError):
                bind(args)
            self.describe("running")
            self.assertEqual(bind(args), CLOUD)

    @patch("ec2.desktop.HTTPConnection")
    def test_guest_checks_imdsv2_document(self, connection):
        conn = connection.return_value
        token = Mock(status=200)
        token.read.return_value = b"token"
        doc = Mock(status=200)
        doc.read.return_value = (
            b'{"accountId":"123456789012","region":"us-east-1",'
            b'"instanceId":"i-0123456789abcdef0","architecture":"arm64",'
            b'"imageId":"ami-00000000000000001"}'
        )
        conn.getresponse.side_effect = [token, doc, Mock(status=403)]
        CLOUD.verify_local()
        connection.assert_called_once_with("169.254.169.254", timeout=3)
        conn.request.assert_called_with(
            "GET",
            "/latest/dynamic/instance-identity/document",
            headers={"X-aws-ec2-metadata-token": "token"},
        )
        with self.assertRaises(RuntimeError):
            CLOUD.verify_local()
        self.assertEqual(conn.request.call_count, 3)
        with (
            patch(
                "ec2.desktop.identity",
                return_value={
                    "accountId": CLOUD.account,
                    "region": CLOUD.region,
                    "instanceId": "different",
                    "imageId": CLOUD.image_id,
                    "architecture": "arm64",
                },
            ),
            self.assertRaises(ValueError),
        ):
            CLOUD.verify_local()

    def setup_plan(self, args, inbound=False):
        image = {
            "ImageId": CLOUD.image_id,
            "OwnerId": CLOUD.account,
            "Architecture": "arm64",
            "Public": False,
            "VirtualizationType": "hvm",
            "State": "available",
            "RootDeviceType": "ebs",
            "RootDeviceName": "/dev/xvda",
            "BlockDeviceMappings": [{"DeviceName": "/dev/xvda", "Ebs": {"Encrypted": True}}],
        }
        subnet = {
            "State": "available",
            "VpcId": "vpc-001",
            "SubnetId": args.subnet_id,
            "AssignIpv6AddressOnCreation": False,
            "MapPublicIpOnLaunch": False,
        }
        group = {
            "GroupId": args.group_id,
            "VpcId": "vpc-001",
            "IpPermissions": ([{"IpProtocol": "-1"}] if inbound else []),
        }
        self.stub.add_response(
            "describe_images",
            {"Images": [image]},
            {"ImageIds": [CLOUD.image_id], "Owners": ["self"]},
        )
        self.stub.add_response(
            "describe_subnets", {"Subnets": [subnet]}, {"SubnetIds": [args.subnet_id]}
        )
        self.stub.add_response(
            "describe_security_groups", {"SecurityGroups": [group]}, {"GroupIds": [args.group_id]}
        )

    def test_admin_dry_run_and_single_private_launch(self):
        args = SimpleNamespace(
            account=CLOUD.account,
            region=CLOUD.region,
            image_id=CLOUD.image_id,
            name="test-001",
            client_token="test-launch-0001",
            subnet_id="subnet-001",
            group_id="sg-001",
            key_name="test",
            instance_type="c8g.medium",
        )
        self.setup_plan(args, inbound=True)
        with self.assertRaises(ValueError):
            plan(self.api, args)
        self.setup_plan(args)
        expected = plan(self.api, args)
        self.assertFalse(expected["NetworkInterfaces"][0]["AssociatePublicIpAddress"])
        self.assertEqual(expected["MaxCount"], 1)
        self.assertEqual(expected["MetadataOptions"]["HttpTokens"], "required")
        self.assertEqual(expected["ClientToken"], args.client_token)
        self.assertNotIn("IamInstanceProfile", expected)
        self.assertIn("first-boot", expected["UserData"])
        sts = sdk("sts")
        with (
            Stubber(sts) as auth,
            patch("ec2.provision.client", side_effect=[sts, self.api] * 2),
            patch("sys.stdout", new_callable=io.StringIO),
        ):
            for apply in (False, True):
                args.apply = apply
                auth.add_response("get_caller_identity", {"Account": CLOUD.account}, {})
                self.setup_plan(args)
                if apply:
                    self.stub.add_response(
                        "run_instances", {"Instances": [instance("pending")]}, expected
                    )
                else:
                    self.stub.add_client_error(
                        "run_instances",
                        "DryRunOperation",
                        expected_params=dict(expected, DryRun=True),
                    )
                provision(args)
            auth.assert_no_pending_responses()
