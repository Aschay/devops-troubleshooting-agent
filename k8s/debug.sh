kubectl get all -n devops-agent
## postgres
#(postgres takes about 3 min in my cluster)
kubectl exec -it deployment/postgres -n devops-agent -- psql -U dev_user -d dev_db -c "SELECT version();"
kubectl exec -n devops-agent deploy/postgres -- pg_isready
## prometheus
kubectl exec -n devops-agent deploy/prometheus -- wget -qO- http://localhost:9090/-/ready
kubectl port-forward -n devops-agent svc/prometheus 9090:9090 ## still cluserIp kinda of service
kubectl port-forward --address 0.0.0.0 -n devops-agent svc/prometheus 9090:9090 ## this work on killercoda
## loki
kubectl run loki-test -n devops-agent --rm -i --restart=Never --image=curlimages/curl:latest  -- curl -s http://loki:3100/ready
##You can explore its API at:
# - /ready — readiness.
# - /metrics — Loki's own operational metrics.
# - /loki/api/v1/query — execute LogQL queries.
# - /loki/api/v1/labels — list available log labels.

## grafana
kubectl run grafana-test -n devops-agent --rm -i --restart=Never --image=curlimages/curl:latest -- curl -v http://grafana:3000/api/health
kubectl port-forward --address 0.0.0.0 -n devops-agent svc/grafana 3000:3000 ## this for killercoda didnt work because of proxy , expose the port with nodeport service
# grafana is taking so much time on  local cluster , mainly because health probe , i think is the starup probe , restart before health check and keeps looping
## it was because of starup probe
##alloy
kubectl logs -n devops-agent deployment/loki --tail=30
kubectl run loki-test -n devops-agent --rm -i --restart=Never --image=curlimages/curl:latest -- curl -G -s "http://loki:3100/loki/api/v1/labels"
kubectl run alloy-test -n devops-agent --rm -i --restart=Never --image=curlimages/curl:latest -- curl -v http://alloy:12345/-/healthy
## kube state metrics
# kubectl apply --dry-run=client -f k8s/06-kube-state-metrics.yaml
kubectl run ksm-test -n devops-agent --rm -i --restart=Never --image=curlimages/curl:latest -- curl -s http://kube-state-metrics:8080/metrics | grep -E '^(kube_pod_info|kube_deployment_status_replicas|kube_node_info)'

## adding scrap or something for premetuhs 
## change the config  and apply -f 02... again and do kubectl rollout restart deployment/prometheus -n devops-agent
## verify that prometheus is scrapi kube metric
kubectl rollout status deployment/prometheus -n devops-agent
kubectl rollout restart deployment/prometheus -n devops-agent
kubectl run prometheus-test -n devops-agent --rm -i --restart=Never --image=curlimages/curl:8.12.1 --command -- curl -s http://prometheus:9090/api/v1/targets
## before careful from strategy  stuck and dont recreate so use 
#  spec:
#   replicas: 1
#   strategy:
#     type: Recreate

 kubectl run prometheus-test -n devops-agent --rm -i  --restart=Never --image=curlimages/curl:latest --command -- curl -s http://prometheus:9090/api/v1/targets | jq

 ## lets verify  that Prometheus has stored Kubernetes pod metrics:
 kubectl exec -n devops-agent prometheus-5447cdc4d4-fvlck -- wget -qO- 'http://localhost:9090/api/v1/query?query=kube_pod_info'


 ### lets work with grafana ui 
 # explore  choose the datasource prometheus or loki
 # for prometheus  promQL enter this kube_pod_info
 # for loki use enter loki query {namespace="devops-agent"} and {namespace="devops-agent", pod=~"alloy-.*"}
 
 ## debug  promethus server
 kubectl port-forward -n devops-agent svc/prometheus-mcp 8080:8080
 kubectl port-forward  --address 0.0.0.0  -n devops-agent svc/prometheus-mcp 8080:8080 

 curl -i -X POST http://localhost:8080/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'

  #or  good formatting 
  curl -s -X POST http://localhost:8080/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' \
  | sed -n 's/^data: //p' \
  | jq .
  # test connectivy between the mcp server and promtheus (does the mcp can do a query)
  curl -s -X POST http://localhost:8080/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"query","arguments":{"query":"up"}}}' \
  | sed -n 's/^data: //p' \
  | jq .
## verify loki ingestion the data from alloy
curl -sG 'http://localhost:30031/loki/api/v1/query_range' \
  --data-urlencode 'query={namespace="devops-agent"}' \
  --data-urlencode 'limit=5' \
  | jq .

## download local llm 
#apply the manifest and pull an adequate image
## inference on my machine is so bad , bad results for small made; big latency for big model
# decide to go with online inference , use 3rd party llm many groq  

## used mcp server
## check 07 manifest
## created specialized promethus specialzed agent and made use that mcp and i tested it


## droped using promethus server now using grafana for both loki and promethus
#create secretes for promethus server checj grafana-mcp-server.env
#create secrets from that file with
kubectl create secret generic grafana-mcp-credentials \
  --namespace devops-agent \
  --from-env-file=grafana-mcp-secrets.env

## verify 
kubectl get secret grafana-mcp-credentials -n devops-agent  