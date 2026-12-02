"""Resolve native Omni view names separately from exported file locations."""
from pathlib import PurePosixPath
import re


class IdentityError(ValueError):
    """A stable diagnostic that does not disclose captured model metadata."""


_NAME = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,254}\Z')
_NAMESPACE = re.compile(r'[A-Za-z][A-Za-z0-9_]*(?: [A-Za-z0-9_]+)*\Z')
_PATH = re.compile(r'[A-Za-z0-9_ ./-]{1,1024}\Z')
_VIEW_KINDS = {'view', 'query_view'}
CONTEXT_KEYS = {'view_names', 'default_schema'}


def _path(value):
    if type(value) is not str or not _PATH.fullmatch(value):
        raise IdentityError('identity.path')
    path = PurePosixPath(value)
    if not path.parts or path.is_absolute() or '..' in path.parts or str(path) != value:
        raise IdentityError('identity.path')
    return path


def _file_identity(path):
    leaf = path.name
    if leaf.endswith(('.yaml', '.yml')):
        leaf = leaf.rsplit('.', 1)[0]
    if leaf in ('model', 'relationships'):
        return leaf, leaf
    for suffix, kind in (('.query.view', 'query_view'), ('.view', 'view'), ('.topic', 'topic')):
        if leaf.endswith(suffix):
            return kind, leaf[:-len(suffix)]
    return None


def _can_name_view(path):
    identity = _file_identity(path)
    if identity:
        return identity[0] in _VIEW_KINDS
    return (len(path.parts) > 1 and path.parts[0] == 'views'
            and path.suffix in ('.yaml', '.yml') and '.' not in path.stem)


def file_kind(path, view_names=None):
    relative = _path(path)
    identity = _file_identity(relative)
    if identity:
        return identity[0]
    if view_names is not None and _can_name_view(relative):
        return 'view'
    return None


def implicit_table_name(path, expected_table=None):
    """Return a physical view's filename stem, optionally requiring an exact pinned table."""
    relative = _path(path)
    identity = _file_identity(relative)
    if identity and identity[0] == 'view':
        name = identity[1]
    elif identity is None and _can_name_view(relative):
        name = relative.stem
    else:
        return None
    if not _NAME.fullmatch(name) or (expected_table is not None and name != expected_table):
        return None
    return name


def normalized_view_names(files, raw_view_names):
    """Read either string orientation using exact paths in this YAML capture."""
    if type(files) is not dict or type(raw_view_names) is not dict or len(raw_view_names) > 10000:
        raise IdentityError('identity.view_names')
    result = {}
    paths_by_name = {}
    for key, value in raw_view_names.items():
        if type(key) is not str or type(value) is not str:
            raise IdentityError('identity.view_names_entry')
        if value == '' and key in files:
            identity = _file_identity(_path(key))
            if identity and identity[0] in ('model', 'relationships', 'topic'):
                continue
        if key in files and _can_name_view(_path(key)) and _NAME.fullmatch(value):
            path, name = key, value
        elif value in files and _can_name_view(_path(value)) and _NAME.fullmatch(key):
            path, name = value, key
        else:
            raise IdentityError('identity.view_names_entry')
        if (path in result and result[path] != name) or (name in paths_by_name and paths_by_name[name] != path):
            raise IdentityError('identity.conflicting_view_names')
        result[path] = name
        paths_by_name[name] = path
    return result


def context_names(context):
    """Validate a normalized context map, including imported views outside a candidate delta."""
    if type(context) is not dict:
        raise IdentityError('identity.context')
    default_schema = context.get('default_schema')
    if 'default_schema' in context and default_schema is not None and (
            type(default_schema) is not str or not default_schema.strip() or len(default_schema) > 255):
        raise IdentityError('identity.default_schema')
    if 'view_names' not in context:
        return None, default_schema
    names = context['view_names']
    if type(names) is not dict or normalized_view_names(names, names) != names:
        raise IdentityError('identity.view_names')
    return names, default_schema


def physical_namespace(definition):
    if type(definition) is not dict:
        return {}
    return {'physical_schema': definition.get('schema'), 'physical_catalog': definition.get('catalog')}


def _folder_name(relative, leaf, default_schema, physical_schema, physical_catalog):
    """Only interpret an exact, corroborated single schema folder."""
    if len(relative.parts) != 2:
        raise IdentityError('identity.view_name_unresolved')
    folder = relative.parts[0]
    segments = folder.split('.')
    if any(value is not None and type(value) is not str for value in (physical_catalog, physical_schema, default_schema)):
        raise IdentityError('identity.invalid_namespace')
    if len(segments) > 2 or not all(_NAMESPACE.fullmatch(segment) for segment in segments):
        raise IdentityError('identity.view_name_unresolved')
    if physical_schema is not None and physical_schema != segments[-1]:
        raise IdentityError('identity.schema_mismatch')
    if len(segments) == 2 and physical_catalog is not None and physical_catalog != segments[0]:
        raise IdentityError('identity.catalog_mismatch')
    if default_schema == folder or (len(segments) == 1 and physical_catalog and
                                    default_schema == physical_catalog + '.' + folder):
        return leaf
    # A short default and a qualified folder with that same schema may refer
    # to different catalogs. The native mapping resolves this case.
    if len(segments) == 2 and default_schema == segments[-1]:
        raise IdentityError('identity.view_name_unresolved')
    if (len(segments) == 1 and default_schema and default_schema.endswith('.' + folder)
            and physical_catalog is None):
        raise IdentityError('identity.view_name_unresolved')
    if physical_schema != segments[-1] or (len(segments) == 2 and physical_catalog != segments[0]):
        raise IdentityError('identity.view_name_unresolved')
    if default_schema is None or '__' in leaf:
        raise IdentityError('identity.view_name_unresolved')
    prefix = '_'.join(segments).replace(' ', '_').lower()
    name = prefix + '__' + leaf.lower()
    if not _NAME.fullmatch(name):
        raise IdentityError('identity.view_name_unresolved')
    return name


def native_identity(path, view_names=None, default_schema=None, *, physical_schema=None, physical_catalog=None):
    """Resolve an exact mapped identity. Older directory-based source bundles retain leaf-name behavior."""
    relative = _path(path)
    identity = _file_identity(relative)
    if view_names is not None and path in view_names:
        name = view_names[path]
        if not _can_name_view(relative) or type(name) is not str or not _NAME.fullmatch(name):
            raise IdentityError('identity.view_names_entry')
        return (identity[0] if identity else 'view'), name
    if identity is None and view_names is not None and _can_name_view(relative):
        raise IdentityError('identity.view_name_unresolved')
    if identity is None or not _NAME.fullmatch(identity[1]):
        return None
    if identity[0] in _VIEW_KINDS and relative.parent != PurePosixPath('.') and (
            view_names is not None or default_schema is not None):
        return identity[0], _folder_name(relative, identity[1], default_schema, physical_schema, physical_catalog)
    return identity


def identity_diagnostics(path, view_names, default_schema=None, **namespace):
    """Surface convention differences while retaining the explicitly registered ID."""
    if view_names is None or path not in view_names:
        return []
    try:
        conventional = native_identity(path, {}, default_schema, **namespace)
    except IdentityError as error:
        return [] if str(error) == 'identity.view_name_unresolved' else [str(error)]
    if conventional and conventional[1] != view_names[path]:
        return ['identity.mapped_name_differs_from_convention']
    return []


def model_identity(path, view_names=None, default_schema=None, **namespace):
    """A query view occupies the same reference namespace as a physical view."""
    if isinstance(path, PurePosixPath):
        path = str(path)
    if type(path) is not str:
        raise IdentityError('identity.path')
    relative = PurePosixPath(path)
    if _file_identity(relative) is None and (
            view_names is None or path not in view_names and not _can_name_view(relative)):
        return None, None
    # Review-page callers historically pass package-storage paths. Native
    # ingestion validates the model-relative path before calling this helper.
    if view_names is None and default_schema is None:
        item = _file_identity(relative)
    else:
        item = native_identity(path, view_names, default_schema, **namespace)
    if not item or not _NAME.fullmatch(item[1]):
        return None, None
    kind, name = item
    return ('view' if kind == 'query_view' else kind), name
