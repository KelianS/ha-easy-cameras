Feature: Frigate, for those who use it

  Background:
    Given Easy Cameras is installed
    And Frigate is connected to Home Assistant
    And the Cameras page is in my menu

  Scenario: A new camera is not watched
    When I add the camera "Front door"
    Then I was asked what Frigate should look for, with nothing chosen
    And Frigate has "Front door", and neither records it nor looks for anything
    And the Cameras page says that "Front door" is not recorded
    And Home Assistant shows "Front door" only once
    And its live video plays

  Scenario: Choose what a camera looks for
    When I add the camera "Front door", and choose people and cars
    Then Frigate looks for people and cars in the small picture of "Front door"
    And Home Assistant shows "Front door" only once

  Scenario: Change my mind
    When I add the camera "Front door", and choose people
    And I choose nothing, in its view
    Then Frigate has "Front door", and neither records it nor looks for anything

  Scenario: What a camera looks for, and someone who is not an administrator
    When I add the camera "Front door", and choose people
    And someone who is not an administrator opens its view
    Then they read that Frigate looks for people, and nothing lets them change it

  Scenario: A camera I set in Frigate myself
    Given Frigate already has my camera, looking for cars
    When I add the camera "Front door"
    Then Frigate still looks for cars there, and I am told to change it in Frigate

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
    And I am told that its certificate is not trusted
    When I type it, and switch off the check of the certificate
    Then Frigate has "Front door", and neither records it nor looks for anything

  Scenario: Go on without Frigate's account
    Given Frigate asks for an account
    When I add the camera "Front door"
    Then I am asked for Frigate's account
    When I go on without Frigate
    Then "Front door" is on the Cameras page

  Scenario: A wrong account for Frigate
    Given Frigate asks for an account
    When I add the camera "Front door"
    And I type a wrong one, and switch off the check of the certificate
    Then I am told that Frigate refused the account

  Scenario: Frigate behind another sign-in
    Given Frigate is behind another sign-in
    When I add the camera "Front door"
    Then I am told that Easy Cameras cannot pass that sign-in
    When I go on without Frigate
    Then "Front door" is on the Cameras page

  Scenario: Remove a camera
    When I add the camera "Front door"
    And I remove "Front door"
    Then Frigate no longer has it

  Scenario: Remove one camera of two
    When I add the camera "Front door", and choose people
    And I add the camera "Garden", and choose people
    And I remove "Front door"
    Then Frigate still looks for people on "Garden"
    And Home Assistant still knows what "Garden" sees

  Scenario: Add a camera back without Easy Cameras
    When I add the camera "Front door", and choose people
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

  Scenario: Remove a camera while Frigate asks for an account
    When I add the camera "Front door"
    And Frigate starts to ask for an account
    And I remove "Front door"
    Then I am told that Frigate still has it, and that it asked for an account

  Scenario: Uninstall Easy Cameras
    When I add the camera "Front door", and choose people
    And I uninstall Easy Cameras
    Then Home Assistant shows its own picture of "Front door" again, beside Frigate's

  Scenario: A camera that does not answer every question
    When I add a camera that does not answer every question
    And I choose people, in its view
    Then Frigate looks for people in the large picture of "Front door"

  Scenario: What I set in Frigate myself stays
    Given Frigate has settings of my own
    When I add the camera "Front door", and choose people
    And I switch its recording off, in its view
    Then Frigate still has my settings

  Scenario: Frigate keeps the people it sees
    When I add the camera "Front door", and choose people
    Then Frigate records "Front door" when it sees a person, and keeps a photo

  Scenario: A person was seen
    When I add the camera "Front door", and choose people
    And Frigate sees a person in front of it
    Then the Cameras page shows how long ago, beside its name
    And its view shows that person, and its videos one press away

  Scenario: A car drives by
    When I add the camera "Front door", and choose people and cars
    And Frigate sees a car in front of it
    Then the Cameras page shows how long ago, beside its name
    And its view lists that car, and its video one press away

  Scenario: Watch a detection
    Given Frigate has the video of a person at "Front door"
    When I open its detections and press the last one
    Then its video plays in place of the live picture
    When I go back to the controls
    Then the live picture plays again

  Scenario: Make my own dashboard
    When I add the camera "Front door", and choose people
    And Frigate sees a person in front of it
    And I add the Easy Cameras card to my dashboard, for "Front door"
    Then I can watch it, turn it, and see its detections

  Scenario: A camera that Frigate has stops answering
    When I add the camera "Front door", and choose people
    And Frigate sees a person in front of it
    And I switch the camera off
    Then the Cameras page says that "Front door" does not answer
    And its view still shows the last person seen

  Scenario: Stop recording
    When I add the camera "Front door", and choose people
    And I switch its recording off, in its view
    Then Frigate no longer records "Front door"
    And Frigate no longer looks for people on "Front door"
    And the Cameras page still shows its picture, and says that "Front door" is not recorded

  Scenario: Pause, then go on
    When I add the camera "Front door", and choose people and cars
    And I switch its recording off, in its view
    And I switch it on again
    Then Frigate looks for people and cars in the small picture of "Front door"

  Scenario: Switch on a camera that looks for nothing
    When I add the camera "Front door"
    And I switch its recording on, in its view
    Then I am told to choose first what it looks for

  Scenario: Switch recording while Frigate does not answer
    When I add the camera "Front door", and choose people
    And Frigate does not answer
    And I switch its recording off, in its view
    Then I am told that Frigate did not change the recording

  Scenario: Add again a camera whose recording was stopped
    When I add the camera "Front door", and choose people
    And I switch its recording off, in its view
    And I remove "Front door"
    And I add the camera "Front door", and choose people
    Then Frigate records "Front door" when it sees a person, and keeps a photo

  Scenario: A camera sent to Frigate before
    Given Frigate has "Front door" from Easy Cameras, without recording
    Then the Cameras page says that "Front door" is not recorded
    When I switch it on
    Then Frigate records "Front door" when it sees a person
    And I am told to restart Frigate to keep photos of people
    When I let Easy Cameras restart Frigate
    Then Frigate records "Front door" when it sees a person, and keeps a photo
    And I am no longer told to restart it

  Scenario: A camera sent to Frigate before, and someone who is not an administrator
    Given Frigate has "Front door" from Easy Cameras, without recording
    When someone who is not an administrator switches its recording on
    Then they are told that an administrator must do it once

  Scenario: Start an automation on what is seen
    When I add the camera "Front door", and choose people and cars
    Then I can start an automation with "Something is seen", for "Front door", and for cars only
