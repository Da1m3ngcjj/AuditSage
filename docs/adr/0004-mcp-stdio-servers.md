# MCP tool servers as independent stdio processes

Bank confirmation and local ERP/Excel capabilities are exposed by standalone MCP servers communicating over stdio, not as in-process function calls. This keeps the project on the real MCP protocol so tool discovery and error handling are exercised, and lets a real bank or credit-bureau adapter replace the mock server without changing the agent graph; the cost is extra process lifecycle and fixture plumbing.
