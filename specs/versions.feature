Feature: The versions everything is tested with
  They are set in bench/.env.

  Scenario: Home Assistant is the expected version
    Then Home Assistant runs the version the tests are meant for

  Scenario: Frigate is the expected version
    Then Frigate runs the version the tests are meant for
