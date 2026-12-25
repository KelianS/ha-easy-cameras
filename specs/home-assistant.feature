Feature: What Home Assistant already does, and we rely on

  Scenario: ONVIF camera
    When I add a camera with its password
    Then its picture shows

  Scenario: ONVIF camera, wrong password
    When I add a camera with a wrong password
    Then the password is refused
    And no camera is added

  Scenario: Live video without Frigate
    Given Frigate knows no camera
    When I add a camera with its password
    Then its live video plays
