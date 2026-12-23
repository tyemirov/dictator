from pathlib import Path
import unittest

import yaml


class ReleaseContractTests(unittest.TestCase):
    repository_root = Path(__file__).resolve().parents[1]
    obsolete_lifecycle_paths = (
        "scripts/verify_go_sdk.py",
        "scripts/generate_go_grpc_stubs.sh",
        "scripts/release.sh",
        "scripts/publish-release.sh",
        "scripts/deploy.sh",
        "scripts/release",
        ".github/workflows/release-gpu.yml",
        ".github/workflows/test.yml",
    )

    def test_release_publishes_only_the_service_image(self) -> None:
        manifest_path = self.repository_root / ".mprlab/deploy/resources.yml"
        manifest = yaml.safe_load(manifest_path.read_text())["mprlab_resources"]
        self.assertEqual(
            set(manifest),
            {"artifacts", "environment", "lifecycle", "owner", "release", "resources", "targets"},
        )
        self.assertEqual(set(manifest["artifacts"]), {"container_images"})
        self.assertEqual(set(manifest["resources"]), {"ghcr"})
        self.assertEqual(set(manifest["targets"]), {"access", "docker_compose", "ingress"})
        image, = manifest["artifacts"]["container_images"]
        repository, = manifest["resources"]["ghcr"]["repositories"]
        project, = manifest["targets"]["docker_compose"]["projects"]
        service, = project["services"]
        self.assertEqual(repository["existing"], {"repository": "ghcr.io/tyemirov/dictator"})
        self.assertEqual(
            service["image"],
            {"artifact": image["id"], "binding": "backend-image", "registry": repository["id"]},
        )

    def test_gateway_uses_the_computercat_service_account_and_preserves_tutosh_elevation(self):
        manifest_path = self.repository_root / ".mprlab/deploy/resources.yml"
        manifest = yaml.safe_load(manifest_path.read_text())["mprlab_resources"]
        self.assertEqual(manifest["release"]["scheme"], "calver")
        access = manifest["targets"]["access"]["hosts"]
        self.assertEqual(access, [{"host": "tutosh", "elevation_password": {"input": "deploy-sudo-password-tutosh"}}])
        inputs = {item["variable"] for item in manifest["environment"]["private_inputs"]}
        self.assertNotIn("DEPLOY_SUDO_PASSWORD_COMPUTERCAT", inputs)
        self.assertIn("DEPLOY_SUDO_PASSWORD_TUTOSH", inputs)

    def test_obsolete_application_lifecycle_is_absent(self):
        for relative_path in self.obsolete_lifecycle_paths:
            self.assertFalse((self.repository_root / relative_path).exists(), relative_path)


if __name__ == "__main__":
    unittest.main()
