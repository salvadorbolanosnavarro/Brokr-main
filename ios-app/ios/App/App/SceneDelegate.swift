import UIKit
import Capacitor

/// Ciclo de vida por escenas (UIScene).
///
/// Desde iOS 27, una app compilada con el SDK nuevo que no adopta UIScene se
/// cierra al arrancar (UIKit: `_UIApplicationEvaluateRuntimeIssueForNoSceneLifecycleAdoption`).
/// La escena carga Main.storyboard (MainViewController, el WebView de
/// Capacitor) según `UIApplicationSceneManifest` en Info.plist.
///
/// Con escenas, iOS ya no llama a los métodos de URL / Universal Links del
/// AppDelegate: llegan aquí y se reenvían a Capacitor igual que antes.
class SceneDelegate: UIResponder, UIWindowSceneDelegate {

    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options connectionOptions: UIScene.ConnectionOptions) {
        guard scene is UIWindowScene else { return }
        // La app se abrió en frío desde un enlace o una actividad.
        if let url = connectionOptions.urlContexts.first?.url {
            _ = ApplicationDelegateProxy.shared.application(UIApplication.shared, open: url, options: [:])
        }
        if let activity = connectionOptions.userActivities.first {
            _ = ApplicationDelegateProxy.shared.application(UIApplication.shared, continue: activity, restorationHandler: { _ in })
        }
    }

    func scene(_ scene: UIScene, openURLContexts URLContexts: Set<UIOpenURLContext>) {
        for context in URLContexts {
            _ = ApplicationDelegateProxy.shared.application(UIApplication.shared, open: context.url, options: [:])
        }
    }

    func scene(_ scene: UIScene, continue userActivity: NSUserActivity) {
        _ = ApplicationDelegateProxy.shared.application(UIApplication.shared, continue: userActivity, restorationHandler: { _ in })
    }
}
