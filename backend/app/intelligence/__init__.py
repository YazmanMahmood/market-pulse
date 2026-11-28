"""Groq as the orchestration layer: profile in, monitored intelligence out.

Five modules, in the order a business moves through them:

* `profile`   -- the conversational profile: what it holds, how the sensitive
                 parts are sealed, and how free text is resolved onto the YAML
                 catalog the existing matcher runs on.
* `onboarding`-- the assistant that collects it, one question at a time.
* `config`    -- turning a profile into a validated monitoring configuration.
* `tools`     -- the fixed set of backend functions the model may request,
                 each tenant-scoped and parameter-validated.
* `orchestrator` -- the monitoring pass: plan with tools, analyse with a
                 schema, persist findings whose sources were really fetched.

Nothing here is industry-specific. The only industry knowledge in the system
stays where it already was -- `config/categories/*.yaml` -- and this layer
reads it rather than restating it.
"""
