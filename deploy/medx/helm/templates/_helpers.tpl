{{- define "medx-api.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "medx-api.fullname" -}}
{{- printf "%s-%s" .Release.Name (include "medx-api.name" .) | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "medx-api.labels" -}}
app.kubernetes.io/name: {{ include "medx-api.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
io.abraxas.medx/deployment-profile: {{ .Values.deploymentProfile }}
{{- end }}