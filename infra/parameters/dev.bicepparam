using '../main.bicep'

param location = 'southindia'
param existingSqlServerName = 'hive-inteldb'
param sqlDatabaseName = 'hive_docIntel_DB'
param appServiceSku = 'B1'
param sqlBreakGlassIp = ''
