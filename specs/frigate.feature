Feature: Frigate, for those who use it

  Background:
    Given Easy Cameras is installed
    And Frigate is connected to Home Assistant

  Scenario: Add a camera
    When I add the camera "Front door"
    Then Frigate looks for people in the small picture of "Front door"
    And Home Assistant shows "Front door" only once
    And its live video plays

  Scenario: Frigate already has it
    Given Frigate already has my camera
    When I add the camera "Front door"
    Then Frigate has my camera only once
    And "Front door" is on the Cameras page

  Scenario: Another camera has the same name
    Given Frigate already has another camera called "Front door"
    When I add the camera "Front door"
    Then Frigate has both

  Scenario: Frigate does not answer
    Given Frigate does not answer
    When I add the camera "Front door"
    Then I am told that Frigate did not take it
    When I go on without Frigate
    Then "Front door" is on the Cameras page

  Scenario: Frigate asks for an account
    Given Frigate asks for an account
    When I add the camera "Front door"
    Then I am asked for Frigate's account
    When I type it
    Then Frigate looks for people in the small picture of "Front door"

  Scenario: A wrong account for Frigate
    Given Frigate asks for an account
    When I add the camera "Front door"
    And I type a wrong one
    Then I am told that Frigate refused the account

  Scenario: Remove a camera
    When I add the camera "Front door"
    And I remove "Front door"
    Then Frigate no longer has it

  Scenario: Add a camera back without Easy Cameras
    When I add the camera "Front door"
    And I remove "Front door"
    And I add it to Home Assistant without Easy Cameras
    Then Home Assistant shows my camera

  Scenario: Remove one that Frigate already had
    Given Frigate already has my camera
    When I add the camera "Front door"
    And I remove "Front door"
    Then Frigate has my camera only once

  Scenario: Remove a camera while Frigate does not answer
    When I add the camera "Front door"
    And Frigate does not answer
    And I remove "Front door"
    Then I am told that Frigate still has it

  Scenario: Frigate keeps the people it sees
    When I add the camera "Front door"
    Then Frigate records "Front door" when it sees a person, and keeps a photo

  Scenario: A person walks by
    When I add the camera "Front door"
    And Frigate sees a person in front of it
    Then the Cameras page shows that person, and how long ago
    And the clips of "Front door" are one press away

  Scenario: A camera that Frigate has stops answering
    When I add the camera "Front door"
    And Frigate sees a person in front of it
    And I switch the camera off
    Then the Cameras page says that "Front door" does not answer
    And still shows the last person seen

  Scenario: Stop recording
    When I add the camera "Front door"
    And I switch its recording off on the Cameras page
    Then Frigate no longer records "Front door"
    And Frigate no longer looks for people on "Front door"
    And the Cameras page still shows its picture

  Scenario: Switch recording while Frigate does not answer
    When I add the camera "Front door"
    And Frigate does not answer
    And I switch its recording off on the Cameras page
    Then I am told that Frigate did not change the recording

  Scenario: Add again a camera whose recording was stopped
    When I add the camera "Front door"
    And I switch its recording off on the Cameras page
    And I remove "Front door"
    And I add the camera "Front door"
    Then Frigate records "Front door" when it sees a person, and keeps a photo

  Scenario: A camera sent to Frigate before
    Given Frigate has "Front door" from Easy Cameras, without recording
    Then the Cameras page shows that its recording is off
    When I switch it on
    Then Frigate records "Front door" when it sees a person
    And I am told to restart Frigate to keep photos of people

  Scenario: Start an automation when a person is seen
    When I add the camera "Front door"
    Then I can start an automation with "A person is seen", for "Front door"
