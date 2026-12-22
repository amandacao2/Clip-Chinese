{{- define "clipzh.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "clipzh.labels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "clipzh.selector" -}}
app.kubernetes.io/name: {{ .root.Chart.Name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{- define "clipzh.image" -}}
{{- $tag := .root.Values.global.imageTag | default .root.Chart.AppVersion -}}
{{- printf "%s/%s:%s" .root.Values.global.imageRegistry .name $tag -}}
{{- end -}}

{{- define "clipzh.secretName" -}}
{{- .Values.secrets.existingSecret | default (printf "%s-secrets" (include "clipzh.fullname" .)) -}}
{{- end -}}

{{- define "clipzh.postgresHost" -}}{{ include "clipzh.fullname" . }}-postgres{{- end -}}
{{- define "clipzh.redisHost" -}}{{ include "clipzh.fullname" . }}-redis{{- end -}}
{{- define "clipzh.minioHost" -}}{{ include "clipzh.fullname" . }}-minio{{- end -}}
{{- define "clipzh.apiHost" -}}{{ include "clipzh.fullname" . }}-api{{- end -}}

{{/* Environment shared by api, worker and jobs. */}}
{{- define "clipzh.env" -}}
- name: CLIPZH_JWT_SECRET
  valueFrom: { secretKeyRef: { name: {{ include "clipzh.secretName" . }}, key: jwt-secret } }
- name: CLIPZH_DATABASE_URL
  valueFrom: { secretKeyRef: { name: {{ include "clipzh.secretName" . }}, key: database-url } }
- name: CLIPZH_REDIS_URL
  valueFrom: { secretKeyRef: { name: {{ include "clipzh.secretName" . }}, key: redis-url } }
- name: CLIPZH_S3_ACCESS_KEY
  valueFrom: { secretKeyRef: { name: {{ include "clipzh.secretName" . }}, key: s3-access-key } }
- name: CLIPZH_S3_SECRET_KEY
  valueFrom: { secretKeyRef: { name: {{ include "clipzh.secretName" . }}, key: s3-secret-key } }
- name: CLIPZH_LLM_API_KEY
  valueFrom: { secretKeyRef: { name: {{ include "clipzh.secretName" . }}, key: llm-api-key, optional: true } }
- name: CLIPZH_EMBEDDING_API_KEY
  valueFrom: { secretKeyRef: { name: {{ include "clipzh.secretName" . }}, key: embedding-api-key, optional: true } }
- name: CLIPZH_DEMO_PASSWORD
  valueFrom: { secretKeyRef: { name: {{ include "clipzh.secretName" . }}, key: demo-password, optional: true } }
{{- with .Values.extraEnv }}
{{ toYaml . }}
{{- end }}
{{- end -}}

{{- define "clipzh.envFrom" -}}
- configMapRef:
    name: {{ include "clipzh.fullname" . }}-config
{{- end -}}

{{- define "clipzh.waitForDeps" -}}
- name: wait-for-deps
  image: {{ include "clipzh.image" (dict "root" . "name" .Values.api.image) }}
  imagePullPolicy: {{ .Values.global.imagePullPolicy }}
  securityContext: {{- toYaml .Values.containerSecurityContext | nindent 4 }}
  command:
    - python3.12
    - -c
    - |
      import os, socket, time, urllib.parse
      targets = [urllib.parse.urlsplit(os.environ[k].replace("+asyncpg", "")) for k in ("CLIPZH_DATABASE_URL", "CLIPZH_REDIS_URL")]
      for t in targets:
          for _ in range(120):
              try:
                  socket.create_connection((t.hostname, t.port or 5432), 2).close()
                  break
              except OSError:
                  time.sleep(2)
          else:
              raise SystemExit(f"{t.hostname} unreachable")
  env: {{- include "clipzh.env" . | nindent 4 }}
  resources:
    requests: { cpu: 10m, memory: 32Mi }
    limits: { cpu: 100m, memory: 64Mi }
{{- end -}}
