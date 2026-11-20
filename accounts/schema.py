def mark_public_operations(result, generator, request, public):
    for path_item in result.get('paths', {}).values():
        for operation in path_item.values():
            if isinstance(operation, dict) and {} in operation.get('security', []):
                operation['security'] = []
    return result