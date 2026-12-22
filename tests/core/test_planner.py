from types import ModuleType

import pytest

from flamapy.core.exceptions import NoCompatibleBackendError
from flamapy.core.manifest import OperationCapability, PluginManifest
from flamapy.core.models.language_level import LanguageLevel, MajorLevel
from flamapy.core.operations.descriptor import OperationDescriptor
from flamapy.core.planner import Plan, PlannerPolicy, plan
from flamapy.core.plugins import Plugin, Plugins

BOOLEAN = LanguageLevel(MajorLevel.BOOLEAN, set())
TYPED = LanguageLevel(MajorLevel.TYPE, set())

EDGES = [('fm', 'pysat'), ('fm', 'bdd'), ('fm', 'z3'), ('fm', 'sharpsat'), ('fm', 'dnnf'), ('bdd', 'x2')]


def _plugin(name, extension, level, operations=None, op_names=('satisfiable',),
            default_backend='pysat'):
    module = ModuleType(f'flamapy.metamodels.{name}')
    module.MANIFEST = PluginManifest(
        name=name, extension=extension, supported_level=level,
        operations=operations or {})
    plugin = Plugin(module=module)
    for op_name in op_names:
        descriptor = OperationDescriptor(
            name=op_name, operation='X', doc='d', returns='Any',
            default_backend=default_backend)
        plugin.append_operation(type(f'{name}_{op_name}', (), {'facade': descriptor}))
    return plugin


def _plan(plugins, operation='satisfiable', level=BOOLEAN, n_features=10, **kwargs):
    return plan(operation, source_extension='fm', model_level=level,
                n_features=n_features, plugins=Plugins(plugins), m2m_edges=EDGES, **kwargs)


def test_the_cheapest_estimate_wins():
    cheap = _plugin('bdd', 'bdd', BOOLEAN,
                    operations={'satisfiable': OperationCapability(cost=10)},
                    default_backend=None)
    costly = _plugin('pysat', 'pysat', BOOLEAN, default_backend=None)
    assert _plan([costly, cheap]).plugin_name == 'bdd'


def test_language_level_filtering():
    result = _plan([_plugin('pysat', 'pysat', BOOLEAN), _plugin('z3', 'z3', TYPED)],
                   level=TYPED)
    assert result.plugin_name == 'z3'


def test_max_features_disqualifies():
    limited = _plugin('bdd', 'bdd', BOOLEAN,
                      operations={'satisfiable': OperationCapability(max_features=300,
                                                                     cost=1)},
                      default_backend=None)
    fallback = _plugin('pysat', 'pysat', BOOLEAN, default_backend=None)
    assert _plan([limited, fallback], n_features=1000).plugin_name == 'pysat'
    assert _plan([limited, fallback], n_features=100).plugin_name == 'bdd'


def test_no_candidates_raises_with_details():
    with pytest.raises(NoCompatibleBackendError, match='pysat'):
        _plan([_plugin('pysat', 'pysat', BOOLEAN)], level=TYPED)


def test_transformation_chain_via_bfs():
    remote = _plugin('x2', 'x2', BOOLEAN, default_backend=None)
    result = _plan([remote])
    assert result.transformation_chain == (('fm', 'bdd'), ('bdd', 'x2'))


def test_unreachable_extension_is_rejected():
    unreachable = _plugin('nowhere', 'nowhere', BOOLEAN, default_backend=None)
    with pytest.raises(NoCompatibleBackendError, match='no transformation path'):
        _plan([unreachable])


def test_artifact_bonus_tips_the_scale():
    first = _plugin('abdd', 'bdd', BOOLEAN, default_backend=None)
    second = _plugin('pysat', 'pysat', BOOLEAN, default_backend=None)
    without = _plan([first, second])
    assert without.plugin_name == 'abdd'  # tie broken by name
    with_artifact = _plan([first, second],
                          artifact_available=lambda ext: ext == 'pysat')
    assert with_artifact.plugin_name == 'pysat'
    assert 'cached artifact' in with_artifact.rationale


def test_deterministic_name_tiebreak():
    result = _plan([_plugin('zeta', 'bdd', BOOLEAN, default_backend=None),
                    _plugin('alpha', 'pysat', BOOLEAN, default_backend=None)])
    assert result.plugin_name == 'alpha'


def test_fm_level_operation_needs_no_chain():
    fm_plugin = _plugin('fm', 'fm', TYPED, op_names=('atomic_sets',),
                        default_backend=None)
    result = _plan([fm_plugin], operation='atomic_sets')
    assert isinstance(result, Plan)
    assert result.transformation_chain == ()
    assert result.target_extension == 'fm'


# --- cost curves, plugin-wide limits, transformation costs, availability, exactness ---------


def _manifest_plugin(name, extension, manifest, op_names=('satisfiable',), default_backend=None):
    module = ModuleType(f'flamapy.metamodels.{name}')
    module.MANIFEST = manifest
    plugin = Plugin(module=module)
    for op_name in op_names:
        descriptor = OperationDescriptor(
            name=op_name, operation='X', doc='d', returns='Any', default_backend=default_backend)
        plugin.append_operation(type(f'{name}_{op_name}', (), {'facade': descriptor}))
    return plugin


def test_cost_curve_picks_the_size_bin():
    curve = PluginManifest(
        name='bdd', extension='bdd', supported_level=BOOLEAN, transformation_cost=0,
        operations={'satisfiable': OperationCapability(cost_curve=((100, 1), (1000, 50)))})
    flat = PluginManifest(
        name='pysat', extension='pysat', supported_level=BOOLEAN, transformation_cost=0,
        operations={'satisfiable': OperationCapability(cost=10)})
    plugins = [_manifest_plugin('bdd', 'bdd', curve), _manifest_plugin('pysat', 'pysat', flat)]
    assert _plan(plugins, n_features=50).plugin_name == 'bdd'      # 1 < 10
    assert _plan(plugins, n_features=500).plugin_name == 'pysat'   # 50 > 10
    assert _plan(plugins, n_features=5000).plugin_name == 'pysat'  # beyond the curve: grows


def test_plugin_wide_max_features_applies_to_undeclared_operations():
    compiled = PluginManifest(name='bdd', extension='bdd', supported_level=BOOLEAN,
                              max_features=300, transformation_cost=0,
                              operations={'satisfiable': OperationCapability(cost=1)})
    fallback = PluginManifest(name='pysat', extension='pysat', supported_level=BOOLEAN,
                              transformation_cost=0)
    plugins = [_manifest_plugin('bdd', 'bdd', compiled, op_names=('satisfiable', 'sampling')),
               _manifest_plugin('pysat', 'pysat', fallback, op_names=('satisfiable', 'sampling'))]
    assert _plan(plugins, operation='sampling', n_features=100).plugin_name == 'bdd'
    assert _plan(plugins, operation='sampling', n_features=1000).plugin_name == 'pysat'
    assert _plan(plugins, operation='satisfiable', n_features=1000).plugin_name == 'pysat'


def test_transformation_cost_is_charged_per_plugin_and_waived_for_built_models():
    bdd = PluginManifest(name='bdd', extension='bdd', supported_level=BOOLEAN,
                         transformation_cost=1000,
                         operations={'satisfiable': OperationCapability(cost=1)})
    pysat = PluginManifest(name='pysat', extension='pysat', supported_level=BOOLEAN,
                           transformation_cost=10,
                           operations={'satisfiable': OperationCapability(cost=5)})
    plugins = [_manifest_plugin('bdd', 'bdd', bdd), _manifest_plugin('pysat', 'pysat', pysat)]
    fresh = _plan(plugins)
    assert fresh.plugin_name == 'pysat' and fresh.estimated_cost == 15
    built = _plan(plugins, available_models={'bdd'})
    assert built.plugin_name == 'bdd' and built.estimated_cost == 1
    assert 'bdd model already built' in built.rationale
    cached = _plan(plugins, artifact_available=lambda ext: ext == 'bdd')
    assert cached.plugin_name == 'bdd' and 'cached artifact for bdd' in cached.rationale


def test_transformation_cost_curve_follows_the_size():
    bdd = PluginManifest(name='bdd', extension='bdd', supported_level=BOOLEAN,
                         transformation_cost_curve=((100, 10), (1000, 5000)),
                         operations={'satisfiable': OperationCapability(cost=0)})
    pysat = PluginManifest(name='pysat', extension='pysat', supported_level=BOOLEAN,
                           transformation_cost=20,
                           operations={'satisfiable': OperationCapability(cost=0)})
    plugins = [_manifest_plugin('bdd', 'bdd', bdd), _manifest_plugin('pysat', 'pysat', pysat)]
    assert _plan(plugins, n_features=50).plugin_name == 'bdd'
    assert _plan(plugins, n_features=500).plugin_name == 'pysat'


def test_the_descriptor_default_backend_gets_no_preference():
    bdd = PluginManifest(name='bdd', extension='bdd', supported_level=BOOLEAN,
                         transformation_cost=0,
                         operations={'satisfiable': OperationCapability(cost=1)})
    pysat = PluginManifest(name='pysat', extension='pysat', supported_level=BOOLEAN,
                           transformation_cost=0,
                           operations={'satisfiable': OperationCapability(cost=50)})
    plugins = [_manifest_plugin('bdd', 'bdd', bdd, default_backend='sat'),
               _manifest_plugin('pysat', 'pysat', pysat, default_backend='sat')]
    assert _plan(plugins).plugin_name == 'bdd'


def test_approximate_implementations_need_permission():
    approx = PluginManifest(name='sharpsat', extension='sharpsat', supported_level=BOOLEAN,
                            transformation_cost=0,
                            operations={'satisfiable': OperationCapability(exact=False, cost=1)})
    exact = PluginManifest(name='bdd', extension='bdd', supported_level=BOOLEAN,
                           transformation_cost=0,
                           operations={'satisfiable': OperationCapability(cost=5000)})
    plugins = [_manifest_plugin('sharpsat', 'sharpsat', approx), _manifest_plugin('bdd', 'bdd', exact)]
    assert _plan(plugins).plugin_name == 'bdd'
    allowed = _plan(plugins, allow_approximate=True)
    assert allowed.plugin_name == 'sharpsat' and 'approximate' in allowed.rationale
    with pytest.raises(NoCompatibleBackendError, match='allow_approximate'):
        _plan([_manifest_plugin('sharpsat', 'sharpsat', approx)])


def _approximate_and_exact(approximate_cost, exact_cost, *, failure=0.0):
    approx = PluginManifest(name='sharpsat', extension='sharpsat', supported_level=BOOLEAN,
                            transformation_cost=0, operations={'satisfiable': OperationCapability(
                                exact=False, cost=approximate_cost,
                                failure_curve=((1000, 0.2),))})
    exact = PluginManifest(name='bdd', extension='bdd', supported_level=BOOLEAN,
                           transformation_cost=0, operations={'satisfiable': OperationCapability(
                               cost=exact_cost, failure_curve=((1000, failure),))})
    return [_manifest_plugin('sharpsat', 'sharpsat', approx),
            _manifest_plugin('bdd', 'bdd', exact)]


def test_an_approximate_implementation_must_save_a_second():
    def chosen(*costs, **options):
        return _plan(_approximate_and_exact(*costs, **options),
                     allow_approximate=True).plugin_name
    assert chosen(1, 900) == 'bdd'
    assert chosen(1, 1100) == 'sharpsat'
    # The exact one may not finish: the approximate one wins below the cap, and at the cap when
    # it fails less often.
    assert chosen(10_000, 300_000) == 'sharpsat'
    assert chosen(300_000, 300_000, failure=0.9) == 'sharpsat'
    assert chosen(300_000, 300_000, failure=0.1) == 'bdd'


def test_unavailable_plugin_is_rejected_with_its_reason():
    missing = PluginManifest(name='dnnf', extension='dnnf', supported_level=BOOLEAN,
                             available=False, unavailable_reason='the d4 binary is not installed')
    plugins = [_manifest_plugin('dnnf', 'dnnf', missing)]
    with pytest.raises(NoCompatibleBackendError, match='d4 binary'):
        _plan(plugins)


# --- calibration ------------------------------------------------------------------------------


def test_uncalibrated_manifests_rank_after_calibrated_ones():
    measured = PluginManifest(name='sdd', extension='sdd', supported_level=BOOLEAN,
                              calibration='2026-11-06', transformation_cost=1000,
                              operations={'satisfiable': OperationCapability(cost=1000)})
    unmeasured = PluginManifest(name='dnnf', extension='dnnf', supported_level=BOOLEAN,
                                transformation_cost=1,
                                operations={'satisfiable': OperationCapability(cost=1)})
    plugins = [_manifest_plugin('sdd', 'sdd', measured),
               _manifest_plugin('dnnf', 'dnnf', unmeasured)]
    EDGES.append(('fm', 'sdd'))
    try:
        result = _plan(plugins)
    finally:
        EDGES.remove(('fm', 'sdd'))
    assert result.plugin_name == 'sdd'
    assert result.alternatives == ('dnnf',)
    only_unmeasured = _plan([_manifest_plugin('dnnf', 'dnnf', unmeasured)])
    assert 'uncalibrated' in only_unmeasured.rationale


# --- estimates at the calibration's time limit --------------------------------------------------


def _capped(name, extension, failure, cost=300_000, transformation_failure=0.0):
    return _manifest_plugin(name, extension, PluginManifest(
        name=name, extension=extension, supported_level=BOOLEAN, calibration='test',
        transformation_cost=0, transformation_failure_curve=((1000, transformation_failure),),
        operations={'satisfiable': OperationCapability(
            cost=cost, failure_curve=((1000, failure),))}), default_backend='bdd')


def test_the_failure_share_orders_the_estimates_at_the_cap():
    # Same estimate after the cap (whatever the excess).
    result = _plan([_capped('bdd', 'bdd', 0.9), _capped('pysat', 'pysat', 0.1, cost=900_000)])
    assert result.plugin_name == 'pysat'
    assert '10% of the calibration models of this size did not' in result.rationale


def test_the_transformation_failures_count_unless_the_model_is_built():
    plugins = [_capped('bdd', 'bdd', 0.1, transformation_failure=0.8),
               _capped('pysat', 'pysat', 0.5)]
    assert _plan(plugins).plugin_name == 'pysat'
    assert _plan(plugins, available_models={'bdd'}).plugin_name == 'bdd'


def test_the_failure_share_does_not_matter_below_the_cap():
    result = _plan([_capped('sharpsat', 'sharpsat', 0.5, cost=10),
                    _capped('pysat', 'pysat', 0.0, cost=20)])
    assert result.plugin_name == 'sharpsat'
    assert 'may not finish' not in result.rationale


def test_plan_to_dict():
    data = Plan('bdd_metamodel', 'bdd', (('fm', 'bdd'),), 'cheap', 1, ('pysat',), 12).to_dict()
    assert data == {'plugin': 'bdd_metamodel', 'backend': 'bdd',
                    'transformation_chain': ['fm', 'bdd'], 'estimated_cost_ms': 12,
                    'rationale': 'cheap', 'alternatives': ['pysat']}
