# Azure Infrastructure Scan Report

**Generated:** 2026-06-29 18:58:29 UTC  
**Subscription(s):** Azure subscription 1, Pay-As-You-Go  
**Tool:** Azure FinOps Scanner  
**Scan Duration:** 82.7s  

---

## 📊 Executive Summary

| Metric | Value |
|---|---|
| Total Resources | **41** |
| Resource Groups | **17** |
| Subscriptions | **2** |
| Total Cost (INR) | **₹546.95** |
| Total Cost (USD) | **$6.5503** |
| Billing Coverage | 2026-06 |
| Metric Data Points | 141 |
| Distinct Resource Types | 14 |
| Distinct Regions | 9 |

---

## ⚠️ Optimisation Signals

*Pre-computed from live Azure telemetry. Each signal is a concrete, actionable finding.*

| Signal | Count | Priority |
|---|---|---|
| Underutilised Compute (CPU < 10%, 30d) | 0 | ✅ None |
| Idle Web Applications (0 requests, 30d) | 4 | 🟡 Medium |
| Zero-Transaction Storage Accounts (30d) | 0 | ✅ None |
| High Memory Pressure (> 80%, 30d) | 0 | ✅ None |
| Resources With No Telemetry | 1 | 🔴 High |
| Degraded / Unknown Provisioning State | 18 | 🔵 Low |

### 🟡 Idle Web Applications

| App | Resource Group | SKU | Est. Monthly Cost |
|---|---|---|---|
| `devops-ai-poc` | devops-ai-rg | — | — |
| `microuserdetails` | micro_users | — | — |
| `nit-prototypeUpload` | nit-func-res | — | — |
| `smartdocsai-dev` | nit-smartdocsdev-rg | — | — |

> **Recommendation:** Stop or delete idle apps. Stopped App Services on Basic+ still incur plan charges — consider moving to Consumption or deleting the plan.

### 🔵 Resources Without Telemetry

These resource types should emit metrics but none were collected.

| Resource | Type | State |
|---|---|---|
| `document-ai-search7` (workwithcopilot) | searchservices | succeeded |

> **Recommendation:** Check if these resources are stopped. Stopped resources still incur storage costs.

### 🔵 Degraded or Unknown State Resources

| Resource | Type | State |
|---|---|---|
| `azureapp-auto` (azureapp-auto-alerts-e33da6-suchitroy3_gmail_com) | actiongroups | Not Reported |
| `Application Insights Smart Detection` (workwithcopilot) | actiongroups | Not Reported |
| `Service Health issue in 'Pay-As-You-Go'` (azureapp-auto-alerts-e33da6-suchitroy3_gmail_com) | activitylogalerts | Not Reported |
| `feappserver` (feappdb) | servers | Not Reported |
| `FEAppDB` (feappdb) | databases | Not Reported |
| `master` (feappdb) | databases | Not Reported |
| `devops-ai-poc` (devops-ai-rg) | sites | Not Reported |
| `FEApp` (feapp) | sites | Not Reported |
| `microuserdetails` (micro_users) | sites | Not Reported |
| `nit-prototypeUpload` (nit-func-res) | sites | Not Reported |
| `smartdocsai-dev` (nit-smartdocsdev-rg) | sites | Not Reported |
| `azfinops-scanner-app` (rg-azure-finops-scanner) | sites | Not Reported |
| `workwithcopilot` (workwithcopilot) | sites | Not Reported |
| `amit-static-app-376638` (amit-clone-1) | staticsites | Not Reported |
| `amit-static-app-376638-698669` (amit-clone-2) | staticsites | Not Reported |
| `amit-static-app-376638-140739` (amit-clone-3) | staticsites | Not Reported |
| `amit-static-app-376638` (amit-env) | staticsites | Not Reported |
| `amit-static-app-376638-698669-clone` (amitclone-99) | staticsites | Not Reported |

---

## 💰 Top Cost Drivers

| Resource | Type | Resource Group | Total INR | Total USD | Billing Months |
|---|---|---|---|---|---|
| `feappdb` | servers | feappdb | ₹375.04 | $4.4915 | 2026-06 |
| `asp-azure-finops-scanner` | serverfarms | rg-azure-finops-scanner | ₹89.53 | $1.0722 | 2026-06 |
| `azure_scanner` | servers | rg-azure-finops-scanner | ₹61.41 | $0.7354 | 2026-06 |
| `suchi-m5s861xi-eastus` | accounts | ai-service-az | ₹11.69 | $0.1400 | 2026-06 |
| `azure_scanner` | servers | feappdb | ₹6.14 | $0.0735 | 2026-06 |
| `aiml-service` | workspaces | ai-ml-service | ₹2.77 | $0.0332 | 2026-06 |
| `sunny-ai-services` | accounts | ai-ml-service | ₹0.25 | $0.0030 | 2026-06 |
| `docstorage7` | storageaccounts | workwithcopilot | ₹0.13 | $0.0016 | 2026-06 |
| `keycred` | vaults | amit-clone-1 | ₹0.00 | $0.0000 | 2026-06 |
| `keycre8fcdce16327f827c` | vaults | amitclone-99 | ₹0.00 | $0.0000 | 2026-06 |
| `keycred-140739` | vaults | amit-clone-3 | ₹0.00 | $0.0000 | 2026-06 |
| `keycre2d0bfdddad970ab4` | vaults | amit-env | ₹0.00 | $0.0000 | 2026-06 |
| `keycred-698669` | vaults | amit-clone-2 | ₹0.00 | $0.0000 | 2026-06 |
| `workwithcopilot` | sites | workwithcopilot | ₹0.00 | $0.0000 | 2026-06 |
| `azfinops-pg-south01` | flexibleservers | rg-azure-finops-scanner | ₹0.00 | $0.0000 | 2026-06 |

---

## 📦 Resource Inventory by Type

### accounts (4)

| Name | Resource Group | Region | SKU | State |
|---|---|---|---|---|
| `sunny-ai-services` | ai-ml-service | eastus | S0 | Succeeded |
| `ai-service-open` | ai-service-az | eastus2 | S0 | Succeeded |
| `suchi-m5s861xi-eastus` | ai-service-az | eastus | S0 | Succeeded |
| `docaisearch7` | workwithcopilot | eastus | S0 | Succeeded |

### actiongroups (2)

| Name | Resource Group | Region | SKU | State |
|---|---|---|---|---|
| `azureapp-auto` | azureapp-auto-alerts-e33da6-suchitroy3_gmail_com | global | — | Not Reported |
| `Application Insights Smart Detection` | workwithcopilot | global | — | Not Reported |

### activitylogalerts (1)

| Name | Resource Group | Region | SKU | State |
|---|---|---|---|---|
| `Service Health issue in 'Pay-As-You-Go'` | azureapp-auto-alerts-e33da6-suchitroy3_gmail_com | global | — | Not Reported |

### components (3)

| Name | Resource Group | Region | SKU | State |
|---|---|---|---|---|
| `microuserdetails` | micro_users | centralus | — | Succeeded |
| `nit-prototypeUpload` | nit-func-res | eastus2 | — | Succeeded |
| `workwithcopilot` | workwithcopilot | centralus | — | Succeeded |

### vaults (5)

| Name | Resource Group | Region | SKU | State |
|---|---|---|---|---|
| `keyCred` | amit-clone-1 | eastus | — | Succeeded |
| `keyCred-698669` | amit-clone-2 | eastasia | — | Succeeded |
| `keyCred-140739` | amit-clone-3 | eastasia | — | Succeeded |
| `keycre2d0bfdddad970ab4` | amit-env | eastasia | — | Succeeded |
| `keycre8fcdce16327f827c` | amitclone-99 | eastasia | — | Succeeded |

### workspaces (1)

| Name | Resource Group | Region | SKU | State |
|---|---|---|---|---|
| `aiml-service` | ai-ml-service | westus2 | Basic | Succeeded |

### workspaces (3)

| Name | Resource Group | Region | SKU | State |
|---|---|---|---|---|
| `amit-logs` | amit-clone-1 | eastasia | — | Succeeded |
| `amit-logs-140739` | amit-clone-3 | eastasia | — | Succeeded |
| `amit-logs` | amit-env | eastasia | — | Succeeded |

### searchservices (2)

| Name | Resource Group | Region | SKU | State |
|---|---|---|---|---|
| `azfinops-scan-search` | rg-azure-finops-scanner | southindia | free | succeeded |
| `document-ai-search7` | workwithcopilot | centralindia | free | succeeded |

### servers (1)

| Name | Resource Group | Region | SKU | State |
|---|---|---|---|---|
| `feappserver` | feappdb | eastus | — | Not Reported |

### databases (2)

| Name | Resource Group | Region | SKU | State |
|---|---|---|---|---|
| `FEAppDB` | feappdb | eastus | Basic | Not Reported |
| `master` | feappdb | eastus | GP_SYSTEM | Not Reported |

### storageaccounts (1)

| Name | Resource Group | Region | SKU | State |
|---|---|---|---|---|
| `docstorage7` | workwithcopilot | centralindia | Standard_LRS | Succeeded |

### serverfarms (4)

| Name | Resource Group | Region | SKU | State |
|---|---|---|---|---|
| `ASP-FEApp-a9ed` | feapp | canadacentral | F1 | Succeeded |
| `ASP-MicroUserServices-9b44` | micro_user_services | centralus | F1 | Succeeded |
| `ASP-nitfuncres-ba81` | nit-func-res | eastus2 | Y1 | Succeeded |
| `asp-azure-finops-scanner` | rg-azure-finops-scanner | southindia | B2 | Succeeded |

### sites (7)

| Name | Resource Group | Region | SKU | State |
|---|---|---|---|---|
| `devops-ai-poc` | devops-ai-rg | canadacentral | — | Not Reported |
| `FEApp` | feapp | canadacentral | — | Not Reported |
| `microuserdetails` | micro_users | centralus | — | Not Reported |
| `nit-prototypeUpload` | nit-func-res | eastus2 | — | Not Reported |
| `smartdocsai-dev` | nit-smartdocsdev-rg | canadacentral | — | Not Reported |
| `azfinops-scanner-app` | rg-azure-finops-scanner | southindia | — | Not Reported |
| `workwithcopilot` | workwithcopilot | centralus | — | Not Reported |

### staticsites (5)

| Name | Resource Group | Region | SKU | State |
|---|---|---|---|---|
| `amit-static-app-376638` | amit-clone-1 | eastasia | Free | Not Reported |
| `amit-static-app-376638-698669` | amit-clone-2 | eastasia | Free | Not Reported |
| `amit-static-app-376638-140739` | amit-clone-3 | eastasia | Free | Not Reported |
| `amit-static-app-376638` | amit-env | eastasia | Free | Not Reported |
| `amit-static-app-376638-698669-clone` | amitclone-99 | eastasia | Free | Not Reported |

---

## 📈 Performance Metrics Snapshot (30-day average)

| Resource | Metric | Avg | Min | Max | P95 |
|---|---|---|---|---|---|
| `ASP-FEApp-a9ed` | BytesReceived | 0.00 Bytes | 0.00 Bytes | 0.00 Bytes | 0.00 Bytes |
| `ASP-FEApp-a9ed` | BytesSent | 0.00 Bytes | 0.00 Bytes | 0.00 Bytes | 0.00 Bytes |
| `ASP-FEApp-a9ed` | DiskQueueLength | 0.00 Count | 0.00 Count | 0.00 Count | 0.00 Count |
| `ASP-FEApp-a9ed` | HttpQueueLength | 0.00 Count | 0.00 Count | 0.00 Count | 0.00 Count |
| `ASP-MicroUserServices-9b44` | BytesReceived | 0.00 Bytes | 0.00 Bytes | 0.00 Bytes | 0.00 Bytes |
| `ASP-MicroUserServices-9b44` | BytesSent | 0.00 Bytes | 0.00 Bytes | 0.00 Bytes | 0.00 Bytes |
| `ASP-MicroUserServices-9b44` | DiskQueueLength | 0.00 Count | 0.00 Count | 0.00 Count | 0.00 Count |
| `ASP-MicroUserServices-9b44` | HttpQueueLength | 0.00 Count | 0.00 Count | 0.00 Count | 0.00 Count |
| `ASP-nitfuncres-ba81` | BytesReceived | 0.00 Bytes | 0.00 Bytes | 0.00 Bytes | 0.00 Bytes |
| `ASP-nitfuncres-ba81` | BytesSent | 0.00 Bytes | 0.00 Bytes | 0.00 Bytes | 0.00 Bytes |
| `ASP-nitfuncres-ba81` | DiskQueueLength | 0.00 Count | 0.00 Count | 0.00 Count | 0.00 Count |
| `ASP-nitfuncres-ba81` | HttpQueueLength | 0.00 Count | 0.00 Count | 0.00 Count | 0.00 Count |
| `FEApp` | AverageResponseTime | 1.19 Seconds | 1.19 Seconds | 1.19 Seconds | 1.19 Seconds |
| `FEApp` | BytesReceived | 5916.00 Bytes | 5916.00 Bytes | 5916.00 Bytes | 5916.00 Bytes |
| `FEApp` | BytesSent | 353.38 Bytes | 0.00 Bytes | 42405.00 Bytes | 0.00 Bytes |
| `FEApp` | CpuTime | 0.00 Seconds | 0.00 Seconds | 0.01 Seconds | 0.00 Seconds |
| `FEApp` | Http2xx | 0.06 Count | 0.00 Count | 7.00 Count | 0.00 Count |
| `FEApp` | Http4xx | 0.00 Count | 0.00 Count | 0.00 Count | 0.00 Count |
| `FEApp` | Http5xx | 0.00 Count | 0.00 Count | 0.00 Count | 0.00 Count |
| `FEApp` | MemoryWorkingSet | 1078545.07 Bytes | 0.00 Bytes | 129425408.00 Bytes | 0.00 Bytes |
| `FEApp` | Requests | 0.06 Count | 0.00 Count | 7.00 Count | 0.00 Count |
| `FEApp` | RequestsInApplicationQueue | 0.00 Count | 0.00 Count | 0.00 Count | 0.00 Count |
| `FEAppDB` | connection_failed | 0.00 Count | 0.00 Count | 0.00 Count | 0.00 Count |
| `FEAppDB` | connection_successful | 1.48 Count | 0.00 Count | 47.00 Count | 6.00 Count |
| `FEAppDB` | cpu_percent | 0.01 Percent | 0.00 Percent | 0.51 Percent | 0.00 Percent |
| `FEAppDB` | deadlock | 0.00 Count | 0.00 Count | 0.00 Count | 0.00 Count |
| `FEAppDB` | dtu_consumption_percent | 0.01 Percent | 0.00 Percent | 0.60 Percent | 0.00 Percent |
| `FEAppDB` | sessions_percent | 0.09 Percent | 0.00 Percent | 2.00 Percent | 0.65 Percent |
| `FEAppDB` | storage | 27914513.07 Bytes | 25427968.00 Bytes | 52953088.00 Bytes | 36634624.00 Bytes |
| `FEAppDB` | storage_percent | 1.06 Percent | 0.81 Percent | 2.00 Percent | 2.00 Percent |
| `FEAppDB` | workers_percent | 0.01 Percent | 0.00 Percent | 0.70 Percent | 0.01 Percent |
| `ai-service-open` | SuccessfulCalls | 0.00 Count | 0.00 Count | 0.00 Count | 0.00 Count |
| `ai-service-open` | TotalCalls | 0.00 Count | 0.00 Count | 0.00 Count | 0.00 Count |
| `ai-service-open` | TotalErrors | 0.00 Count | 0.00 Count | 0.00 Count | 0.00 Count |
| `asp-azure-finops-scanner` | BytesReceived | 175257.89 Bytes | 0.00 Bytes | 4503433.00 Bytes | 942211.00 Bytes |
| `asp-azure-finops-scanner` | BytesSent | 295440.17 Bytes | 0.00 Bytes | 9017954.00 Bytes | 2073706.00 Bytes |
| `asp-azure-finops-scanner` | CpuPercentage | 11.24 Percent | 4.56 Percent | 33.73 Percent | 25.23 Percent |
| `asp-azure-finops-scanner` | DiskQueueLength | 0.00 Count | 0.00 Count | 0.00 Count | 0.00 Count |
| `asp-azure-finops-scanner` | HttpQueueLength | 0.00 Count | 0.00 Count | 0.00 Count | 0.00 Count |
| `asp-azure-finops-scanner` | MemoryPercentage | 63.78 Percent | 48.47 Percent | 74.44 Percent | 72.69 Percent |
| `azfinops-scan-search` | SearchLatency | 0.00 Seconds | 0.00 Seconds | 0.00 Seconds | 0.00 Seconds |
| `azfinops-scan-search` | SearchQueriesPerSecond | 1.00 CountPerSecond | 1.00 CountPerSecond | 1.00 CountPerSecond | 1.00 CountPerSecond |
| `azfinops-scan-search` | ThrottledSearchQueriesPercentage | 0.00 Percent | 0.00 Percent | 0.00 Percent | 0.00 Percent |
| `azfinops-scanner-app` | AverageResponseTime | 4.86 Seconds | 0.16 Seconds | 10.91 Seconds | 7.94 Seconds |
| `azfinops-scanner-app` | BytesReceived | 1769450.50 Bytes | 14518.00 Bytes | 4580203.00 Bytes | 4349366.00 Bytes |
| `azfinops-scanner-app` | BytesSent | 308639.62 Bytes | 0.00 Bytes | 10344653.00 Bytes | 2121964.00 Bytes |
| `azfinops-scanner-app` | CpuTime | 12.78 Seconds | 0.00 Seconds | 371.99 Seconds | 86.55 Seconds |
| `azfinops-scanner-app` | Http2xx | 20.79 Count | 0.00 Count | 697.00 Count | 72.00 Count |
| `azfinops-scanner-app` | Http4xx | 1.00 Count | 0.00 Count | 54.00 Count | 4.00 Count |
| `azfinops-scanner-app` | Http5xx | 0.31 Count | 0.00 Count | 28.00 Count | 0.00 Count |

*...91 more metric rows in azure_data_latest.json*

---

## 🗂️ Resource Groups

| Name | Subscription | Region | Resources | State |
|---|---|---|---|---|
| ai-ml-service | Pay-As-You-Go | westus2 | 2 | Succeeded |
| ai-service-az | Pay-As-You-Go | centralus | 2 | Succeeded |
| amit-clone-1 | Pay-As-You-Go | eastasia | 3 | Succeeded |
| amit-clone-2 | Pay-As-You-Go | eastasia | 2 | Succeeded |
| amit-clone-3 | Pay-As-You-Go | eastasia | 3 | Succeeded |
| amit-env | Pay-As-You-Go | eastasia | 3 | Succeeded |
| amitclone-99 | Pay-As-You-Go | eastasia | 2 | Succeeded |
| azureapp-auto-alerts-e33da6-suchitroy3_gmail_com | Pay-As-You-Go | eastus | 2 | Succeeded |
| devops-ai-rg | Pay-As-You-Go | canadacentral | 1 | Succeeded |
| FEApp | Pay-As-You-Go | canadacentral | 2 | Succeeded |
| FEAppDB | Pay-As-You-Go | eastus | 3 | Succeeded |
| Micro_User_Services | Pay-As-You-Go | centralus | 1 | Succeeded |
| Micro_users | Pay-As-You-Go | eastus | 2 | Succeeded |
| nit-func-res | Pay-As-You-Go | eastus | 3 | Succeeded |
| nit-smartdocsDev-RG | Pay-As-You-Go | canadacentral | 1 | Succeeded |
| rg-azure-finops-scanner | Azure subscription 1 | centralindia | 3 | Succeeded |
| workwithcopilot | Pay-As-You-Go | centralus | 6 | Succeeded |

---

## 🤖 Ready-to-Use AI Analysis Prompt

Copy the text below and paste it into Claude, ChatGPT, or any AI assistant
**together with this entire document** as context:

```
You are an Azure cloud cost optimisation and infrastructure expert.
I have provided you with a complete scan report of my Azure infrastructure above.

Please perform a deep analysis and provide:
1. A prioritised list of cost optimisation actions with estimated monthly savings
2. Specific SKU right-sizing recommendations for underutilised resources
3. Resources that appear to be orphaned or unused (safe to delete)
4. Security and reliability risks you can identify from the inventory
5. A 3-month roadmap with quick wins (this week), medium-term (this month), and strategic (this quarter)
6. Estimated total monthly savings if all recommendations are implemented

Format your response with clear sections, resource names, and specific Azure actions.
```

---

*Generated by [Azure FinOps Scanner](https://github.com). Data reflects a point-in-time snapshot — verify in Azure portal before taking action.*
