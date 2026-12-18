// Scribe – Azure-Infrastruktur
// Container App + Azure Files (Datenablage) + Azure Speech (Foundry/AI Services) mit MAI-Transcribe
// Authentifizierung gegenüber Speech und ACR via User-Assigned Managed Identity (keine Schlüssel).

@description('Region für alle Ressourcen. Muss MAI-Transcribe unterstützen (z.B. westeurope, northeurope, swedencentral).')
param location string = 'westeurope'

@description('Namenspräfix (nur Kleinbuchstaben/Ziffern)')
@maxLength(12)
param prefix string = 'scribe'

@description('Name einer bestehenden Azure Container Registry (im selben Ressourcengruppe)')
param acrName string

@description('Container-Image, z.B. scribe:1')
param image string = 'scribe:latest'

@description('Transkriptionsmodell')
@allowed([ 'MAI-Transcribe-2.5', 'MAI-Transcribe-2' ])
param transcribeModel string = 'MAI-Transcribe-2.5'

@description('Standardsprache (leer = automatische Erkennung), z.B. de')
param transcribeLocale string = ''

@description('Optional: Postfach, das zu Besprechungen eingeladen wird (z.B. scribe@firma.ch)')
param scribeMailbox string = ''

@description('Optional: Entra-App für Microsoft Graph (Calendars.Read, Anwendungsberechtigung)')
param graphTenantId string = ''
param graphClientId string = ''
@secure()
param graphClientSecret string = ''

var suffix = uniqueString(resourceGroup().id)
var calendarEnabled = !empty(scribeMailbox) && !empty(graphClientSecret)

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${prefix}-logs-${suffix}'
  location: location
  properties: { sku: { name: 'PerGB2018' }, retentionInDays: 30 }
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${prefix}-id'
  location: location
}

resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = {
  name: acrName
}

resource acrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(acr.id, identity.id, 'acrpull')
  scope: acr
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '7f951dda-4ed3-4680-a7ca-43fe172d538d')
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource speech 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: '${prefix}-speech-${suffix}'
  location: location
  kind: 'AIServices'
  sku: { name: 'S0' }
  properties: {
    customSubDomainName: '${prefix}-speech-${suffix}'
    publicNetworkAccess: 'Enabled'
    disableLocalAuth: true
  }
}

resource speechUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(speech.id, identity.id, 'cogsvcuser')
  scope: speech
  properties: {
    // Cognitive Services User
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'a97b65f3-24c7-4388-baec-2e87135dc908')
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: take('${prefix}st${suffix}', 24)
  location: location
  kind: 'StorageV2'
  sku: { name: 'Standard_LRS' }
  properties: {
    minimumTlsVersion: 'TLS1_2'
    allowBlobPublicAccess: false
    supportsHttpsTrafficOnly: true
  }
}

resource fileService 'Microsoft.Storage/storageAccounts/fileServices@2023-05-01' = {
  parent: storage
  name: 'default'
}

resource share 'Microsoft.Storage/storageAccounts/fileServices/shares@2023-05-01' = {
  parent: fileService
  name: 'scribe-data'
  properties: { shareQuota: 512 }
}

resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: '${prefix}-env'
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
  }
}

resource envStorage 'Microsoft.App/managedEnvironments/storages@2024-03-01' = {
  parent: env
  name: 'scribedata'
  properties: {
    azureFile: {
      accountName: storage.name
      accountKey: storage.listKeys().keys[0].value
      shareName: share.name
      accessMode: 'ReadWrite'
    }
  }
}

resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-app'
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${identity.id}': {} }
  }
  dependsOn: [ acrPull, speechUser, envStorage ]
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      ingress: {
        external: true
        targetPort: 8000
        transport: 'auto'
        allowInsecure: false
      }
      registries: [ { server: acr.properties.loginServer, identity: identity.id } ]
      secrets: calendarEnabled ? [ { name: 'graph-secret', value: graphClientSecret } ] : []
    }
    template: {
      containers: [
        {
          name: 'scribe'
          image: '${acr.properties.loginServer}/${image}'
          resources: { cpu: json('1.0'), memory: '2Gi' }
          env: concat([
            { name: 'AZURE_SPEECH_ENDPOINT', value: speech.properties.endpoint }
            { name: 'AZURE_CLIENT_ID', value: identity.properties.clientId }
            { name: 'TRANSCRIBE_MODEL', value: transcribeModel }
            { name: 'TRANSCRIBE_LOCALE', value: transcribeLocale }
            { name: 'DATA_DIR', value: '/data' }
          ], calendarEnabled ? [
            { name: 'SCRIBE_MAILBOX', value: scribeMailbox }
            { name: 'GRAPH_TENANT_ID', value: graphTenantId }
            { name: 'GRAPH_CLIENT_ID', value: graphClientId }
            { name: 'GRAPH_CLIENT_SECRET', secretRef: 'graph-secret' }
          ] : [])
          volumeMounts: [ { volumeName: 'data', mountPath: '/data' } ]
          probes: [
            { type: 'Liveness', httpGet: { path: '/healthz', port: 8000 }, periodSeconds: 30 }
          ]
        }
      ]
      // Genau eine Instanz: Sitzungszustand und Hintergrundjobs laufen im Prozess.
      scale: { minReplicas: 1, maxReplicas: 1 }
      volumes: [ { name: 'data', storageType: 'AzureFile', storageName: envStorage.name } ]
    }
  }
}

output appUrl string = 'https://${app.properties.configuration.ingress.fqdn}'
output speechEndpoint string = speech.properties.endpoint
output appName string = app.name
