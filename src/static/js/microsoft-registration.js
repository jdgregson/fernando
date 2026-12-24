const field = (id) => document.getElementById(id);
const groups = {
  Mail: [
    "Read",
    "ReadBasic",
    "ReadWrite",
    "Send",
    "Read.Shared",
    "ReadBasic.Shared",
    "ReadWrite.Shared",
    "Send.Shared",
  ],
  Calendars: [
    "Read",
    "ReadBasic",
    "ReadWrite",
    "Read.Shared",
    "ReadWrite.Shared",
  ],
  Files: [
    "Read",
    "Read.All",
    "ReadWrite",
    "ReadWrite.All",
    "ReadWrite.AppFolder",
  ],
  Tasks: ["Read", "ReadWrite", "Read.Shared", "ReadWrite.Shared"],
  Contacts: ["Read", "ReadWrite"],
  Notes: ["Read", "Read.All", "ReadWrite", "ReadWrite.All"],
};
for (const [group, permissions] of Object.entries(groups)) {
  const section = document.createElement("div");
  const title = document.createElement("strong");
  title.textContent = group;
  section.append(title);
  for (const permission of permissions) {
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.className = "ui-checkbox";
    input.value = `${group}.${permission}`;
    label.append(input, " " + input.value);
    section.append(label);
  }
  field("permissions").append(section);
}
field("uris").value = location.origin + "/static/microsoft-callback.html";
function invalidate() {
  field("callbacks").hidden = field("setup").elements.method.value === "device";
  field("output").hidden = true;
  field("error").textContent = "";
  field("copy").textContent = "Copy script";
  URL.revokeObjectURL(field("download").href);
}
field("setup").oninput = invalidate;
for (const id of ["all", "clear"])
  field(id).onclick = () => {
    for (const input of field("permissions").querySelectorAll("input"))
      input.checked = id === "all";
    invalidate();
  };
field("setup").onsubmit = (event) => {
  event.preventDefault();
  invalidate();
  const method = field("setup").elements.method.value;
  const device = method !== "browser";
  const browser = method !== "device";
  const uris = browser
    ? [...new Set(field("uris").value.trim().split(/\s+/).filter(Boolean))]
    : [];
  if (
    uris.some(
      (uri) =>
        !/^https:\/\/[a-zA-Z0-9.-]+(:[0-9]+)?\/static\/microsoft-callback\.html$/.test(
          uri,
        ) || !URL.canParse(uri),
    )
  )
    return (field("error").textContent =
      "Use exact HTTPS Fernando callback URLs.");
  const scopes = [
    "User.Read",
    "offline_access",
    ...Array.from(
      field("permissions").querySelectorAll(":checked"),
      (input) => input.value,
    ),
  ];
  const displayName = field("appName").value.trim();
  const tenantId = field("tenantId").value.trim().toLowerCase();
  if (
    tenantId &&
    !/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/.test(tenantId)
  )
    return (field("error").textContent =
      "Enter a tenant GUID or leave it blank for automatic detection.");
  if (!displayName)
    return (field("error").textContent = "Enter an Azure app display name.");
  const config = {
    displayName,
    signInAudience: "AzureADMyOrg",
    isFallbackPublicClient: device,
  };
  if (uris.length) config.publicClient = { redirectUris: uris };
  const shell = field("setup").elements.shell.value;
  const ps = shell === "PowerShell";
  const extension = ps ? ".ps1" : ".sh";
  const filename = "register-fernando" + extension;
  const script = (ps ? powerShell : bash)(config, scopes, tenantId);
  field("shellName").textContent = ps
    ? "PowerShell 7.3+"
    : "Bash (requires jq)";
  field("runCommand").textContent = (ps ? "./" : "bash ./") + filename;
  field("download").download = filename;
  field("download").textContent = "Download " + extension;
  field("script").value = script;
  field("download").href = URL.createObjectURL(
    new Blob([script], { type: "text/plain" }),
  );
  field("output").hidden = false;
  field("output").scrollIntoView();
};

function bash(config, scopes, tenantId) {
  const literal = (value) =>
    "'" + JSON.stringify(value).replaceAll("'", "'\\''") + "'";
  return `#!/usr/bin/env bash
(
set -euo pipefail
config=${literal(config)}
name=$(jq -er '.displayName' <<<"$config")
tenant=$(az account show --query tenantId -o tsv)
expected='${tenantId}'
[[ "$tenant" =~ ^[[:xdigit:]]{8}(-[[:xdigit:]]{4}){3}-[[:xdigit:]]{12}$ ]] || { echo 'No valid Azure CLI tenant. Run az login first.' >&2; exit 1; }
[[ -z "$expected" || "$(tr A-F a-f <<<"$tenant")" == "$expected" ]] || { echo "Active tenant $tenant differs from $expected. Run az login --tenant $expected" >&2; exit 1; }
echo "Checking Microsoft Graph authentication in tenant $tenant"
if ! az account get-access-token --resource-type ms-graph -o none; then
  echo 'No registration created. For portal timeouts, retry at https://shell.azure.com/.' >&2
  exit 1
fi
echo "Registering $name in tenant $tenant"
graph=00000003-0000-0000-c000-000000000000
scopes=${literal(scopes)}
api=https://graph.microsoft.com/v1.0
existing=$(az ad app list --display-name="$name" --query 'length(@)' -o tsv)
[[ "$existing" == 0 ]] || { echo "$name already exists. Review it in Entra." >&2; exit 1; }
resource=$(az ad sp show --id "$graph" --query '{id:id,permissions:oauth2PermissionScopes}' -o json)
resourceId=$(jq -er '.id' <<<"$resource")
body=$(jq -ec --argjson app "$config" --argjson requested "$scopes" --arg graph "$graph" '
  (.permissions | map(select(.isEnabled)) | INDEX(.value)) as $byName |
  $app + {requiredResourceAccess: [{resourceAppId: $graph, resourceAccess:
    ($requested | map({type:"Scope", id: ($byName[.].id // error("Unknown delegated scope: " + .))}))
  }]}' <<<"$resource")
client=$(az rest --method post --url "$api/applications" --headers Content-Type=application/json --body "$body" --query appId -o tsv)
echo "Tenant ID: $tenant"
echo "Client ID: $client"
principal=$(az ad sp create --id "$client" --query id -o tsv)
echo "Tenant-wide delegated permissions for $name in $tenant: $scopes"
read -r -p 'Type GRANT to grant admin consent: ' consent </dev/tty
[[ "$consent" == GRANT ]] || { echo 'Registration created without consent.'; exit 1; }
grant=$(jq -ecn --arg client "$principal" --arg resource "$resourceId" --argjson scopes "$scopes" '
  {clientId:$client,resourceId:$resource,consentType:"AllPrincipals",scope:($scopes | join(" "))}')
az rest --method post --url "$api/oauth2PermissionGrants" --headers Content-Type=application/json --body "$grant" -o none
echo 'Registration complete. Sign in from Fernando > Settings > Connectors > Microsoft 365.'
)
`;
}

function powerShell(config, scopes, tenantId) {
  const json = JSON.stringify({ config, scopes }).replace(
    /['\u2018-\u201b\u0085\u2028\u2029]/g,
    (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"),
  );
  return `& {
  $ErrorActionPreference = 'Stop'
  function Invoke-AzCli {
    az @args
    if ($LASTEXITCODE -ne 0) { throw "Azure CLI failed ($LASTEXITCODE)." }
  }
  $settings = '${json}' | ConvertFrom-Json -AsHashtable
  $app = $settings.config
  $name = $app.displayName
  $scopes = $settings.scopes
  $tenant = Invoke-AzCli account show --query tenantId -o tsv
  $expected = '${tenantId}'
  if (!$tenant -or $tenant -notmatch '^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$') { throw 'No valid Azure CLI tenant. Run az login first.' }
  if ($expected -and $tenant -ne $expected) { throw "Active tenant $tenant differs from $expected. Run az login --tenant $expected" }
  Write-Host "Checking Microsoft Graph authentication in tenant $tenant"
  az account get-access-token --resource-type ms-graph -o none
  if ($LASTEXITCODE -ne 0) {
    throw 'No registration created. For portal timeouts, retry at https://shell.azure.com/.'
  }
  Write-Host "Registering $name in tenant $tenant"
  $existing = Invoke-AzCli ad app list "--display-name=$name" --query 'length(@)' -o tsv
  if ($existing -ne '0') { throw "$name already exists. Review it in Entra." }
  $graph = '00000003-0000-0000-c000-000000000000'
  $api = 'https://graph.microsoft.com/v1.0'
  $resource = Invoke-AzCli ad sp show --id $graph -o json | ConvertFrom-Json
  $access = foreach ($scope in $scopes) {
    $permission = $resource.oauth2PermissionScopes | Where-Object { $_.isEnabled -and $_.value -ceq $scope }
    if (!$permission.id) { throw "Unknown delegated scope: $scope" }
    @{ type = 'Scope'; id = $permission.id }
  }
  $app.requiredResourceAccess = @(@{ resourceAppId = $graph; resourceAccess = @($access) })
  $body = $app | ConvertTo-Json -Depth 10 -Compress
  $client = Invoke-AzCli rest --method post --url "$api/applications" --headers 'Content-Type=application/json' --body $body --query appId -o tsv
  Write-Host "Tenant ID: $tenant"
  Write-Host "Client ID: $client"
  $principal = Invoke-AzCli ad sp create --id $client --query id -o tsv
  Write-Host "Tenant-wide delegated permissions for $name in $($tenant): $scopes"
  if ((Read-Host 'Type GRANT to grant admin consent') -cne 'GRANT') { throw 'Registration created without consent.' }
  $grant = @{ clientId = $principal; resourceId = $resource.id; consentType = 'AllPrincipals'; scope = $scopes -join ' ' } | ConvertTo-Json -Compress
  Invoke-AzCli rest --method post --url "$api/oauth2PermissionGrants" --headers 'Content-Type=application/json' --body $grant -o none
  Write-Host 'Registration complete. Sign in from Fernando > Settings > Connectors > Microsoft 365.'
}
`;
}
field("copy").onclick = async () => {
  await navigator.clipboard.writeText(field("script").value);
  field("copy").textContent = "Copied";
};
invalidate();
