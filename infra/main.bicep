// FinOps Scanner — dev infra in AZET-RG-Hanover (short resource names).
// Uses existing hive-inteldb + azscan schema — no new SQL Server.

targetScope = 'resourceGroup'

param location string = 'southindia'
param existingSqlServerName string = 'hive-inteldb'
param sqlDatabaseName string = 'hive_docIntel_DB'
param appServiceSku string = 'B1'
param sqlBreakGlassIp string = ''

var tags = {
  Project: 'FinOpsScanner'
  Environment: 'dev'
}

var aspName = 'finops-plan'
var webAppName = 'finops0'
var kvName = 'finops-kv'
var miName = 'finops-id'
var storageAccountName = 'finops0st'
var searchName = 'finops-search'
var blobContainerName = 'scan-reports'

resource existingSqlServer 'Microsoft.Sql/servers@2023-08-01-preview' existing = {
  name: existingSqlServerName
}

resource sqlDatabase 'Microsoft.Sql/servers/databases@2023-08-01-preview' existing = {
  parent: existingSqlServer
  name: sqlDatabaseName
}

resource allowAzureServices 'Microsoft.Sql/servers/firewallRules@2023-08-01-preview' = {
  parent: existingSqlServer
  name: 'AllowAzureServices-FinOps'
  properties: {
    startIpAddress: '0.0.0.0'
    endIpAddress: '0.0.0.0'
  }
}

resource sqlBreakGlass 'Microsoft.Sql/servers/firewallRules@2023-08-01-preview' = if (!empty(sqlBreakGlassIp)) {
  parent: existingSqlServer
  name: 'FinOpsBreakGlass-${replace(sqlBreakGlassIp, '.', '-')}'
  properties: {
    startIpAddress: sqlBreakGlassIp
    endIpAddress: sqlBreakGlassIp
  }
}

resource managedIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: miName
  location: location
  tags: tags
}

resource keyVault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: kvName
  location: location
  tags: tags
  properties: {
    sku: {
      family: 'A'
      name: 'standard'
    }
    tenantId: subscription().tenantId
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 7
    publicNetworkAccess: 'Enabled'
  }
}

resource storageAccount 'Microsoft.Storage/storageAccounts@2023-01-01' = {
  name: storageAccountName
  location: location
  tags: tags
  sku: {
    name: 'Standard_LRS'
  }
  kind: 'StorageV2'
  properties: {
    minimumTlsVersion: 'TLS1_2'
    allowBlobPublicAccess: false
    supportsHttpsTrafficOnly: true
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-01-01' = {
  parent: storageAccount
  name: 'default'
}

resource scanReportsContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-01-01' = {
  parent: blobService
  name: blobContainerName
  properties: {
    publicAccess: 'None'
  }
}

resource searchService 'Microsoft.Search/searchServices@2023-11-01' = {
  name: searchName
  location: location
  tags: tags
  sku: {
    name: 'free'
  }
  properties: {
    replicaCount: 1
    partitionCount: 1
    hostingMode: 'default'
    publicNetworkAccess: 'enabled'
  }
}

resource appServicePlan 'Microsoft.Web/serverFarms@2023-12-01' = {
  name: aspName
  location: location
  tags: tags
  sku: {
    name: appServiceSku
    tier: 'Basic'
  }
  kind: 'linux'
  properties: {
    reserved: true
  }
}

resource webApp 'Microsoft.Web/sites@2023-12-01' = {
  name: webAppName
  location: location
  tags: tags
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${managedIdentity.id}': {}
    }
  }
  properties: {
    serverFarmId: appServicePlan.id
    httpsOnly: true
    clientAffinityEnabled: true
    siteConfig: {
      linuxFxVersion: 'PYTHON|3.12'
      appCommandLine: 'bash deploy/startup.sh'
      alwaysOn: true
      ftpsState: 'Disabled'
      minTlsVersion: '1.2'
      appSettings: [
        { name: 'SCM_DO_BUILD_DURING_DEPLOYMENT', value: 'true' }
        { name: 'ENABLE_ORYX_BUILD', value: 'true' }
        { name: 'WEBSITES_CONTAINER_START_TIME_LIMIT', value: '900' }
        { name: 'AZURE_CONFIG_DIR', value: '/home/.azure' }
        { name: 'SQL_SERVER', value: existingSqlServer.properties.fullyQualifiedDomainName }
        { name: 'SQL_DATABASE', value: sqlDatabaseName }
        { name: 'SQL_SCHEMA', value: 'azscan' }
        { name: 'SQL_ENCRYPT', value: 'true' }
        { name: 'SQL_TRUST_SERVER_CERTIFICATE', value: 'false' }
        { name: 'SQL_POOL_SIZE', value: '5' }
        { name: 'SQL_MAX_OVERFLOW', value: '10' }
        { name: 'METRICS_LOOKBACK_DAYS', value: '30' }
        { name: 'COST_LOOKBACK_DAYS', value: '30' }
        { name: 'MAX_CONCURRENT_SUBSCRIPTIONS', value: '3' }
        { name: 'MAX_CONCURRENT_RESOURCES', value: '20' }
        { name: 'LOG_LEVEL', value: 'INFO' }
        { name: 'AZURE_LOG_LEVEL', value: 'WARNING' }
        { name: 'BLOB_STORAGE_ENABLED', value: 'true' }
        { name: 'BLOB_STORAGE_ACCOUNT', value: storageAccount.name }
        { name: 'BLOB_STORAGE_CONTAINER', value: blobContainerName }
        { name: 'BLOB_STORAGE_PREFIX', value: 'reports' }
        { name: 'AI_SEARCH_ENABLED', value: 'true' }
        { name: 'AI_SEARCH_ENDPOINT', value: 'https://${searchService.name}.search.windows.net' }
        { name: 'AI_SEARCH_INDEX', value: 'scan-reports' }
        { name: 'AI_SEARCH_INDEXER', value: 'scan-reports-indexer' }
        { name: 'AI_SEARCH_AUTO_INDEX', value: 'true' }
      ]
    }
  }
}

output webAppName string = webApp.name
output webAppUrl string = 'https://${webApp.properties.defaultHostName}'
output keyVaultName string = keyVault.name
output keyVaultUri string = keyVault.properties.vaultUri
output managedIdentityClientId string = managedIdentity.properties.clientId
output managedIdentityPrincipalId string = managedIdentity.properties.principalId
output storageAccountName string = storageAccount.name
output searchServiceName string = searchService.name
output searchEndpoint string = 'https://${searchService.name}.search.windows.net'
output sqlServerFqdn string = existingSqlServer.properties.fullyQualifiedDomainName
output sqlDatabaseName string = sqlDatabase.name
output sqlAdminLogin string = existingSqlServer.properties.administratorLogin
