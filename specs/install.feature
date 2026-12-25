Feature: Install Easy Cameras

  Scenario: First time
    When I add Easy Cameras
    Then Home Assistant only asks to confirm
    When I confirm
    Then the Cameras page is in the menu
    And Easy Cameras looks for my first camera

  Scenario: Second time
    Given Easy Cameras is installed
    When I add Easy Cameras
    Then Home Assistant says it is already installed

  Scenario: Uninstall
    Given Easy Cameras is installed
    When I add the camera "Front door"
    And I uninstall Easy Cameras
    Then the Cameras page is no longer in the menu
    And Home Assistant has my camera only once
