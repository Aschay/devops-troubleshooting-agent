Step1
# Initialize project
uv init

# Create virtual environment and install dependencies
uv sync

# Add dependencies
uv add fastapi langgraph langchain langchain-groq

# Add development dependencies
uv add --dev pytest ruff

# Run application
uv run uvicorn app.main:app --reload

# Run tests
uv run pytest

step 2

# Next step — add the integration dependencies:
uv add mcp kubernetes python-telegram-bot sqlalchemy psycopg[binary] prometheus-client

This covers MCP, Kubernetes, Telegram, PostgreSQL access and Prometheus metrics.

We'll add the Loki client and remaining infrastructure integrations when we implement them.


step3 project architecture

 mkdir -p src/devops_agent/{api,agent,mcp_server,integrations,notifications,database,remediation,core}
 find src/devops_agent -mindepth 1 -type d -exec touch {}/__init__.py \;

src/
└── devops_agent/
    ├── __init__.py
    ├── api/             # FastAPI endpoints and alert receiver
    ├── agent/           # LangGraph workflow, state, nodes
    ├── mcp_server/      # Custom Kubernetes MCP server and tools
    ├── integrations/    # Kubernetes, Prometheus, Loki, ArgoCD clients
    ├── notifications/   # Telegram bot and approval messages
    ├── database/        # PostgreSQL models, queries, persistence
    ├── remediation/     # Approved remediation operations
    └── core/            # Settings, configuration, shared utilities

step4    add main file and edit project.toml to run the file
step 5 uv add pydantic-settings (pojo , records and validation )
step 6 add .env in gitignore dont forgot , add confi file to call these from app 
uv run python -c "from devops_agent.core.config import settings; print('Environment:', settings.environment); print('PostgreSQL:', settings.postgres_database_url.split('@')[-1]); print('Ollama:', settings.ollama_host); print('Prometheus:', settings.prometheus_url); print('Loki:', settings.loki_url)"
step 7 dockercompose and get the services running 
The Grafana-Prometheus-Loki stack is an open-source observability solution that collects, stores, and visualizes system data.
• 📊 Prometheus tracks metrics (the what and when—e.g., CPU spikes, error rates).
• 📜 Loki gathers logs (the why—e.g., error text, stack traces).
• 🎨 Grafana visualizes both on interactive dashboards, allowing you to jump from a metric spike directly to the corresponding log entry.
move to k8s becuase of issues of k8s metrics and alloy( i will get back to this )

step 8
kubectl create namespace devops-agent
in this look at debug.sh in k8s provisioning infra

step 9 prepare the agent 
Incident / Alert
       |
       v
   LangGraph
       |
       v
  Analyze Incident
       |
       v
 Collect Evidence
   /    |     \
  /     |      \
K8s  Prometheus  Loki
  \     |      /
   \    |     /
       v
  Analyze Evidence
       |
       v
  Root Cause Analysis
       |
       v
  Incident Report
  add the state and the graph
  uv run python -c "from devops_agent.agent.graph import graph; print(graph.invoke({'incident': {'description': 'Test incident'}}))"
  changed the graph now to read logs and traces for k8s
  uv run python -c "from devops_agent.agent.graph import graph; print(graph.invoke({'incident': {'description': 'Check pods', 'namespace': 'devops-agent'}}))"
  ok now about promethus nodeport not recmmand but agent needs to access it 
  #curl http://localhost:30090/-/ready
  #curl http://localhost:30090/api/v1/query?query=up | jq
  now made everything aysch collected from k8s and promethus added service and made sepration for clear graph
   can see the graph workflow added this uv add --dev "langgraph-cli[inmem]"  with it json pointing to graph.py
   fix the sequential added concurency 
   Why I left it unconditional: We haven't implemented anomaly detection or defined what evidence should trigger additional log collection. speakig about 
   loki after this to
I dont know if u  know but we left the dertministic workflow and now we re trying the agent ? propably theres a note somewhere here
step 10 , download the mcp and test
to test we have to Test it in three stages: Kubernetes deployment, Prometheus connectivity, then MCP tool calls.
rollout status with k8s and pod running
connectivity curl -i -X POST http://localhost:8080/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
  