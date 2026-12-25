Feature: What Home Assistant does on its own
  Easy Cameras relies on this and does not redo it. A change here breaks it.

  Background:
    Given a simulated ONVIF camera on the network

  Scenario: The right password gives the picture
    When I add the camera to Home Assistant with the right password
    Then Home Assistant shows the camera's picture

  Scenario: A wrong password is refused
    When I add the camera to Home Assistant with a wrong password
    Then Home Assistant refuses the password
    And no camera is added

  Scenario: The live video plays without Frigate
    Given Frigate knows no camera
    When I add the camera to Home Assistant with the right password
    Then its live video plays in Home Assistant
