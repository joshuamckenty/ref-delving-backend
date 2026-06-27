redis: docker run -p 6379:6379 -it -v `pwd`/redis-data:/data --rm redislabs/redisgraph:edge
storage: docker run -e PORT=9023 -p 9023:9023 -it -v `pwd`/buckets:/storage --rm oittaa/gcp-storage-emulator
neo: docker run --env NEO4J_AUTH=neo4j/dev --env NEO4J_dbms_logs_query_enabled=True --env NEO4J_dbms_logs_query_threshold=0 -p7474:7474 -p7687:7687 -it -v `pwd`/neo-data:/data neo4j:latest
