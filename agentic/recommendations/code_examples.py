"""
Code example generator — Terraform/Bicep, Azure CLI, PowerShell snippets.
"""

from __future__ import annotations

from agentic.recommendations.models import BusinessRecommendation, CodeExamples

_AZURE_DOCS = "https://learn.microsoft.com/azure"


def generate_code_examples(rec: BusinessRecommendation) -> CodeExamples:
    """Produce automation snippets when resource context is available."""
    name = rec.resource_name or "my-resource"
    rtype = (rec.resource_type or "").lower()
    rid = rec.resource_id or ""
    rg = _resource_group(rid)
    sub = _subscription(rid)

    examples = CodeExamples()

    if "microsoft.compute/virtualmachines" in rtype:
        examples.azure_cli = (
            f"# Right-size or deallocate VM\n"
            f"az vm deallocate --resource-group {rg} --name {name}\n"
            f"az vm resize --resource-group {rg} --name {name} --size Standard_B2s"
        )
        examples.powershell = (
            f"Stop-AzVM -ResourceGroupName '{rg}' -Name '{name}' -Force\n"
            f"$vm = Get-AzVM -ResourceGroupName '{rg}' -Name '{name}'\n"
            f"$vm.HardwareProfile.VmSize = 'Standard_B2s'\n"
            f"Update-AzVM -ResourceGroupName '{rg}' -VM $vm"
        )
        examples.terraform_bicep = (
            f'resource vm "Microsoft.Compute/virtualMachines@2023-09-01" = {{\n'
            f'  name: \'{name}\'\n'
            f'  location: resourceGroup().location\n'
            f'  properties: {{\n'
            f'    hardwareProfile: {{ vmSize: \'Standard_B2s\' }}\n'
            f'  }}\n'
            f'}}'
        )
    elif "microsoft.web/sites" in rtype:
        examples.azure_cli = (
            f"az webapp stop --resource-group {rg} --name {name}\n"
            f"# After validation:\n"
            f"az webapp delete --resource-group {rg} --name {name}"
        )
        examples.powershell = (
            f"Stop-AzWebApp -ResourceGroupName '{rg}' -Name '{name}'\n"
            f"Remove-AzWebApp -ResourceGroupName '{rg}' -Name '{name}' -Force"
        )
    elif "microsoft.storage/storageaccounts" in rtype:
        examples.azure_cli = (
            f"az storage account update --resource-group {rg} --name {name} "
            f"--access-tier Cool"
        )
        examples.powershell = (
            f"Set-AzStorageAccount -ResourceGroupName '{rg}' -Name '{name}' "
            f"-AccessTier Cool"
        )
    elif rec.category == "Security" and "network" in rtype:
        examples.azure_cli = (
            f"az network nsg rule list --resource-group {rg} --nsg-name {name} -o table"
        )
    elif rec.category == "FinOps" and sub:
        examples.azure_cli = (
            f"az consumption usage list --subscription {sub} "
            f"--start-date $(date -v-30d +%Y-%m-%d) --end-date $(date +%Y-%m-%d)"
        )

    return examples


def default_references(rec: BusinessRecommendation) -> list[str]:
    refs = [f"{_AZURE_DOCS}/advisor/advisor-overview"]
    cat = rec.category
    if cat == "FinOps":
        refs.append(f"{_AZURE_DOCS}/cost-management-billing/costs/cost-analysis")
    elif cat == "Security":
        refs.append(f"{_AZURE_DOCS}/security/fundamentals/overview")
    elif cat == "Compliance":
        refs.append(f"{_AZURE_DOCS}/compliance/")
    elif cat == "DevOps":
        refs.append(f"{_AZURE_DOCS}/azure-monitor/overview")
    elif cat == "Governance":
        refs.append(f"{_AZURE_DOCS}/governance/policy/overview")
    if rec.resource_type:
        refs.append(f"{_AZURE_DOCS}/templates/")
    return refs


def _resource_group(resource_id: str) -> str:
    parts = (resource_id or "").split("/")
    try:
        idx = parts.index("resourceGroups")
        return parts[idx + 1]
    except (ValueError, IndexError):
        return "myResourceGroup"


def _subscription(resource_id: str) -> str:
    parts = (resource_id or "").split("/")
    try:
        idx = parts.index("subscriptions")
        return parts[idx + 1]
    except (ValueError, IndexError):
        return "00000000-0000-0000-0000-000000000000"
