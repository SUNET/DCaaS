"""Unit tests for NetboxClient tenant scoping and registration workflows."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pynetbox
import pytest

from app.integrations.netbox import NetboxClient
from app.models import ImportServerItem, RegisterServerRequest
from app.workflow import import_server, register_server


class TestNetboxClientTenantScoping:
    @patch("app.integrations.netbox.pynetbox.api")
    def test_get_sites_inferred_from_tenant_racks(self, mock_pynetbox):
        mock_api = mock_pynetbox.return_value
        mock_api.dcim.racks.filter.return_value = [
            SimpleNamespace(site=SimpleNamespace(slug="dcoa", name="DCOA")),
            SimpleNamespace(site=SimpleNamespace(slug="dcoa", name="DCOA")),
        ]

        nb = NetboxClient(tenant="tenant-a")
        sites = nb.get_sites()
        mock_api.dcim.racks.filter.assert_called_once_with(tenant="tenant-a")
        mock_api.dcim.sites.all.assert_not_called()
        assert sites == [{"slug": "dcoa", "name": "DCOA"}]

    @patch("app.integrations.netbox.pynetbox.api")
    def test_get_locations_and_racks_filtered_by_tenant(self, mock_pynetbox):
        mock_api = mock_pynetbox.return_value
        mock_api.dcim.racks.filter.side_effect = [
            [
                SimpleNamespace(location=SimpleNamespace(slug="rb06", name="RB06")),
                SimpleNamespace(location=SimpleNamespace(slug="rb06", name="RB06")),
            ],
            [
                SimpleNamespace(id=10, name="RA07"),
            ],
        ]

        nb = NetboxClient(tenant="tenant-a")
        locs = nb.get_locations("dcoa")
        racks = nb.get_racks("rb06")

        assert mock_api.dcim.racks.filter.call_args_list == [
            (("site",), {"site": "dcoa", "tenant": "tenant-a"})[1:],
            (("location",), {"location": "rb06", "tenant": "tenant-a"})[1:],
        ]

        assert locs == [{"slug": "rb06", "name": "RB06"}]
        assert racks == [{"id": 10, "name": "RA07"}]

    @patch("app.integrations.netbox.pynetbox.api")
    def test_get_prefixes_filtered_by_tenant(self, mock_pynetbox):
        mock_api = mock_pynetbox.return_value
        mock_api.ipam.prefixes.filter.return_value = [
            SimpleNamespace(prefix="10.16.28.0/24", description="BMC net"),
        ]

        nb = NetboxClient(tenant="tenant-a")
        prefixes = nb.get_prefixes()
        mock_api.ipam.prefixes.filter.assert_called_once_with(role="bmc")
        assert prefixes == [{"prefix": "10.16.28.0/24", "description": "BMC net"}]

    @patch("app.integrations.netbox.pynetbox.api")
    def test_get_prefixes_returns_empty_on_invalid_role(self, mock_pynetbox):
        mock_api = mock_pynetbox.return_value
        mock_api.ipam.prefixes.filter.side_effect = pynetbox.RequestError(MagicMock(status_code=400, text="invalid role"))

        nb = NetboxClient(tenant="tenant-a")
        assert nb.get_prefixes() == []

    @patch("app.integrations.netbox.pynetbox.api")
    def test_get_tenants_filtered_by_sunetcloud(self, mock_pynetbox):
        mock_api = mock_pynetbox.return_value
        mock_api.tenancy.tenants.filter.return_value = [
            SimpleNamespace(slug="tenant-a", name="Tenant A"),
        ]

        nb = NetboxClient()
        tenants = nb.get_tenants()

        mock_api.tenancy.tenants.filter.assert_called_once_with(group="sunetcloud")
        assert tenants == [{"slug": "tenant-a", "name": "Tenant A"}]

    @patch("app.integrations.netbox.pynetbox.api")
    def test_create_device_assigns_tenant_and_scopes_rack_lookup(self, mock_pynetbox):
        mock_api = mock_pynetbox.return_value
        mock_api.dcim.devices.filter.return_value = []
        mock_api.dcim.racks.get.return_value = SimpleNamespace(id=42)
        mock_api.dcim.devices.create.return_value = SimpleNamespace(id=999)

        nb = NetboxClient(tenant="tenant-a")
        device_id, created = nb.create_device(
            name="rb06-ra07u10",
            site="dcoa",
            location="rb06",
            rack="RA07",
            position=10,
            device_type="supermicro-1u",
            device_role="k8s-worker",
            tenant="tenant-a",
        )

        assert created is True
        assert device_id == 999
        mock_api.dcim.racks.get.assert_called_once_with(
            name="RA07", location="rb06", tenant="tenant-a"
        )
        mock_api.dcim.devices.create.assert_called_once_with(
            name="rb06-ra07u10",
            site={"slug": "dcoa"},
            location={"slug": "rb06"},
            rack=42,
            position=10,
            face="front",
            device_type={"slug": "supermicro-1u"},
            role={"slug": "k8s-worker"},
            status="planned",
            tenant={"slug": "tenant-a"},
        )

    @patch("app.integrations.netbox.pynetbox.api")
    def test_allocate_bmc_ip_scopes_prefix_and_assigns_tenant(self, mock_pynetbox):
        mock_api = mock_pynetbox.return_value
        mock_api.dcim.interfaces.get.return_value = SimpleNamespace(count_ipaddresses=0)

        mock_prefix = MagicMock()
        mock_prefix.available_ips.create.return_value = SimpleNamespace(address="10.16.28.15/24")
        mock_api.ipam.prefixes.get.return_value = mock_prefix

        nb = NetboxClient(tenant="tenant-a")
        ip, created = nb.allocate_bmc_ip("rb06-ra07u10", 55, "10.16.28.0/24", "tenant-a")

        assert created is True
        assert ip == "10.16.28.15"
        mock_api.ipam.prefixes.get.assert_called_once_with(prefix="10.16.28.0/24")
        mock_prefix.available_ips.create.assert_called_once_with({
            "description": "rb06-ra07u10 BMC",
            "assigned_object_type": "dcim.interface",
            "assigned_object_id": 55,
            "tenant": {"slug": "tenant-a"},
        })


class TestWorkflowTenantPropagation:
    @pytest.mark.asyncio
    @patch("app.workflow.Metal3Client")
    @patch("app.workflow.KeaClient")
    @patch("app.workflow.OpenBaoClient")
    @patch("app.workflow.NetboxClient")
    async def test_register_server_passes_tenant_to_netbox(
        self, mock_nb_cls, mock_bao_cls, mock_kea_cls, mock_m3_cls
    ):
        mock_nb = mock_nb_cls.return_value
        mock_nb.create_device.return_value = (101, True)
        mock_nb.create_bmc_interface.return_value = (202, True)
        mock_nb.allocate_bmc_ip.return_value = ("10.16.28.50", True)

        mock_kea = mock_kea_cls.return_value
        mock_kea.add_reservation = AsyncMock()

        req = RegisterServerRequest(
            bmc_mac="3CECEFA19CE8",
            bmc_password="secret",
            site="dcoa",
            location="rb06",
            rack="RA07",
            position=12,
            device_type="supermicro-1u",
            device_role="k8s-worker",
            bmc_prefix="10.16.28.0/24",
            tenant="tenant-a",
        )

        res = await register_server(req)

        assert res.status.value == "registered"
        mock_nb_cls.assert_called_once_with(tenant="tenant-a")
        mock_nb.create_device.assert_called_once_with(
            name="rb06-ra07u12",
            site="dcoa",
            location="rb06",
            rack="RA07",
            position=12,
            device_type="supermicro-1u",
            device_role="k8s-worker",
            tenant="tenant-a",
        )
        mock_nb.allocate_bmc_ip.assert_called_once_with(
            "rb06-ra07u12", 202, "10.16.28.0/24", "tenant-a"
        )

    @pytest.mark.asyncio
    @patch("app.workflow.Metal3Client")
    @patch("app.workflow.KeaClient")
    @patch("app.workflow.OpenBaoClient")
    @patch("app.workflow.NetboxClient")
    async def test_import_server_passes_tenant_to_netbox(
        self, mock_nb_cls, mock_bao_cls, mock_kea_cls, mock_m3_cls
    ):
        mock_nb = mock_nb_cls.return_value
        mock_nb.create_device.return_value = (101, True)
        mock_nb.create_bmc_interface.return_value = (202, True)
        mock_nb.allocate_bmc_ip.return_value = ("10.16.28.51", True)

        mock_kea = mock_kea_cls.return_value
        mock_kea.add_reservation = AsyncMock()

        item = ImportServerItem(
            device_name="rb06-ra07u13",
            bmc_mac="3CECEFA19CE8",
            bmc_password="secret",
            site="dcoa",
            location="rb06",
            rack="RA07",
            position=13,
            device_type="supermicro-1u",
            device_role="k8s-worker",
            bmc_prefix="10.16.28.0/24",
            tenant="tenant-a",
        )

        res = await import_server(item)

        assert res.status == "ok"
        mock_nb_cls.assert_called_once_with(tenant="tenant-a")
        mock_nb.create_device.assert_called_once_with(
            name="rb06-ra07u13",
            site="dcoa",
            location="rb06",
            rack="RA07",
            position=13,
            device_type="supermicro-1u",
            device_role="k8s-worker",
            tenant="tenant-a",
        )

