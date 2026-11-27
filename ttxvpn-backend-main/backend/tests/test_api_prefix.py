from app.main import app


def test_all_backend_api_routes_use_unversioned_api_prefix():
    paths = {
        context.path
        for router in app.routes
        if hasattr(router, "effective_route_contexts")
        for context in router.effective_route_contexts()
    }

    assert "/api/auth/providers" in paths
    assert "/api/plans" in paths
    assert "/api/users/{telegram_id}/devices" in paths
    assert "/api/heleket" in paths
    assert "/api/platega" in paths
    assert not any(path.startswith("/api/v1") for path in paths)
