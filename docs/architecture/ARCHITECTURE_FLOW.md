# AIGuide Standalone Architecture Flow (Mermaid)

## Version 1: High-Level Overview

```mermaid
flowchart TD
    A[Initialization Layer]
    B[Perception & Analysis Layer]
    C[Decision & Execution Layer]
    D[Feedback & Evaluation Layer]

    A --> B
    B --> C
    C --> D

    A -->|configure runtime, environment| B
    B -->|observe page, extract semantics| C
    C -->|select actions, execute browser interactions| D
    D -->|update memory, coverage, results| A
```

## Version 2: Detailed Academic-Style Architecture

```mermaid
flowchart TD
    subgraph InitializationLayer[Initialization Layer]
        A[Execution Configuration Module]
        B[Runtime Parameterization Module]
        C[AUT Environment Initialization]
    end

    subgraph PerceptionLayer[Perception and Analysis Layer]
        H[Page Observation Module]
        I[Perception Interpretation Module]
        J[Semantic Resource Filtering Module]
        K[DOM, Form, and Link Analysis Module]
    end

    subgraph DecisionLayer[Decision and Execution Layer]
        L{Decision State Controller}
        M[Rule-Based Strategy Module]
        N[LLM Diagnostic and Repair Module]
        MAll[Policy Execution Subsystem]
        P[Action Selection and Execution Planning]
        Q[Browser Interaction Execution]
    end

    subgraph FeedbackLayer[Feedback and Evaluation Layer]
        R[Outcome Observation and Diagnosis]
        S[Graph Memory and Plan Update Module]
        T[Coverage and Trace Evaluation Module]
        U[Logging, Snapshot, and Result Export Module]
        V[Historical Replay and Recovery Feedback]
        W[Result Aggregation and Presentation Layer]
        X[User Interface and Analytical Inspection]
        O[Termination and Outcome Logging]
    end

    A --> B
    B --> C
    C --> E[Core Scheduling Engine]
    E --> F[Environment Adaptation Layer]
    F --> G[Browser Execution Engine]
    G --> H

    H --> I --> J --> K
    K --> L

    L -->|rule-based path| M
    L -->|LLM diagnostic path| N
    L -->|termination outcome| O

    M --> MAll
    MAll --> P
    N --> P
    P --> Q
    Q --> R

    R --> S
    R --> T
    R --> U
    S --> V
    V --> I
    T --> W
    U --> W
    O --> W
    W --> X
```

## Key Note

- Version 1 is a high-level, four-block overview meant for a quick conceptual map.
- Version 2 preserves the existing detailed architecture with academic-style module naming and subgraph grouping.
- Both versions can coexist in the same documentation, with Version 1 serving as the broad framing and Version 2 as the implementation-aware elaboration.
