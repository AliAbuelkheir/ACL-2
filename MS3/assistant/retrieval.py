"""Run one template with the extracted entities and package the result for the LLM and the trace."""
from assistant import graph
from assistant.templates import TEMPLATES

NO_DATA = 'The knowledge graph has no data for that question.'


def plain(value):
    # Neo4j dates become 'YYYY-MM-DD' text, so the rows are plain JSON
    if hasattr(value, 'iso_format'):
        return value.iso_format()
    return value


def retrieve(template_name, entities):
    """Run the template with only the parameters it declares.

    Returns everything the LLM prompt and the retrieval trace need. When the
    query returns no rows, 'message' says so; the LLM is never asked to fill the gap.
    """
    template = TEMPLATES[template_name]
    missing = [p for p in template['params'] if p not in entities]
    if missing:
        raise ValueError('missing entities for ' + template_name + ': ' + ', '.join(missing))

    params = {p: entities[p] for p in template['params']}
    rows = [{key: plain(value) for key, value in row.items()} for row in graph.run(template['cypher'], params)]

    return {
        'template': template_name,
        'intent': template['intent'],
        'cypher': template['cypher'].strip(),
        'params': params,
        'scope': template['scope'],
        'rows': rows,
        'empty': len(rows) == 0,
        'message': NO_DATA if len(rows) == 0 else None,
    }
