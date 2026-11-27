param(
    [string]$ContainerName = "science351_postgres",
    [string]$DbUser = "science351",
    [string]$DbName = "science351",
    [string]$BackupDir = (Join-Path (Split-Path -Parent $PSScriptRoot) "backups")
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $BackupDir)) {
    New-Item -ItemType Directory -Path $BackupDir -Force | Out-Null
}

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$dumpFile = Join-Path $BackupDir "science351_postgres_${stamp}.dump"
$sqlFile  = Join-Path $BackupDir "science351_postgres_${stamp}.sql"

Write-Host "A gerar backup PostgreSQL ($ContainerName / $DbName)..."
docker exec $ContainerName pg_dump -U $DbUser -d $DbName -Fc -f "/tmp/science351_backup.dump"
Write-Host "A validar integridade do dump..."
$tocLines = docker exec $ContainerName pg_restore --list "/tmp/science351_backup.dump"
$tocCount = ($tocLines | Measure-Object -Line).Lines
$tableDataCount = ($tocLines | Select-String "TABLE DATA" | Measure-Object -Line).Lines

docker cp "${ContainerName}:/tmp/science351_backup.dump" $dumpFile
docker exec $ContainerName rm -f "/tmp/science351_backup.dump"

docker exec $ContainerName pg_dump -U $DbUser -d $DbName --no-owner --no-privileges -f "/tmp/science351_backup.sql"
docker cp "${ContainerName}:/tmp/science351_backup.sql" $sqlFile
docker exec $ContainerName rm -f "/tmp/science351_backup.sql"

Write-Host "Backup concluido:"
Write-Host "  - Binario (.dump): $dumpFile ($([Math]::Round((Get-Item $dumpFile).Length / 1MB, 2)) MB, $tocCount entradas TOC, $tableDataCount tabelas com dados)"
Write-Host "  - SQL (.sql)     : $sqlFile ($([Math]::Round((Get-Item $sqlFile).Length / 1MB, 2)) MB)"
