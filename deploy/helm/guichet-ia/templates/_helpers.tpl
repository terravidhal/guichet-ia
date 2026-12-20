{{- define "guichet-ia.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "guichet-ia.fullname" -}}
{{- printf "%s" (include "guichet-ia.name" .) -}}
{{- end -}}

{{- define "guichet-ia.labels" -}}
app.kubernetes.io/name: {{ include "guichet-ia.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "guichet-ia.selectorLabels" -}}
app.kubernetes.io/name: {{ include "guichet-ia.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "guichet-ia.image" -}}
{{ printf "%s:%s" .Values.image.repository .Values.image.tag }}
{{- end -}}

{{- define "guichet-ia.modelsClaim" -}}
{{- if .Values.models.create -}}
{{ include "guichet-ia.fullname" . }}-models
{{- else -}}
{{ .Values.models.existingClaim }}
{{- end -}}
{{- end -}}

{{- define "guichet-ia.securityContext" -}}
runAsNonRoot: true
runAsUser: 10001
runAsGroup: 10001
fsGroup: 10001
seccompProfile:
  type: RuntimeDefault
{{- end -}}

{{- define "guichet-ia.containerSecurityContext" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities:
  drop: ["ALL"]
{{- end -}}
