# Kubernetes Specialist Implementation

## Overview

This implementation provides a read-only Kubernetes investigation
specialist using Kubernetes-native resource identification.

The specialist uses:

- `api_version`
- `kind`
- `name`
- `namespace`

It does not require the model to guess internal resource IDs.

## Files

The implementation consists of:

```text
src/devops_agent/
├── services/
│   └── kubernetes_service.py
└── agent/
    ├── tools/
    │   └── kubernetes_tools.py
    └── subagents/
        └── kubernetes_agent.py